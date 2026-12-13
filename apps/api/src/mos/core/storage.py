"""S3-compatible object storage (AWS S3 in staging/production, MinIO locally).

Browsers upload directly with a presigned POST whose policy pins the key, the content type
and a size range, so file bytes never pass through the API process. boto3 is synchronous,
so calls run in a worker thread.
"""

import asyncio
import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

    from mos.core.config import Settings


@dataclass(frozen=True)
class PresignedUpload:
    url: str
    fields: dict[str, str]
    expires_at: datetime


@dataclass(frozen=True)
class ObjectInfo:
    size: int
    content_type: str | None


class ObjectStore(Protocol):
    async def presign_upload(
        self, key: str, content_type: str, max_bytes: int, expires_seconds: int
    ) -> PresignedUpload: ...

    async def presign_download(
        self, key: str, filename: str, content_type: str, expires_seconds: int
    ) -> str: ...

    async def head(self, key: str) -> ObjectInfo | None: ...

    async def read(self, key: str, max_bytes: int) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    async def put_once(self, key: str, data: bytes, content_type: str) -> None: ...


class ObjectExistsError(Exception):
    """``put_once`` found an object at the key already; stored objects are never replaced."""


class S3ObjectStore:
    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    @classmethod
    def from_settings(cls, settings: "Settings") -> "S3ObjectStore":
        secret = settings.s3_secret_access_key
        client = boto3.client(
            "s3",
            region_name=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            # None on AWS: the instance/task role supplies credentials.
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=secret.get_secret_value() if secret else None,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return cls(client, settings.s3_bucket)

    async def presign_upload(
        self, key: str, content_type: str, max_bytes: int, expires_seconds: int
    ) -> PresignedUpload:
        def call() -> dict[str, Any]:
            return self._client.generate_presigned_post(
                Bucket=self._bucket,
                Key=key,
                Fields={"Content-Type": content_type},
                Conditions=[
                    {"Content-Type": content_type},
                    ["content-length-range", 1, max_bytes],
                ],
                ExpiresIn=expires_seconds,
            )

        post = await asyncio.to_thread(call)
        return PresignedUpload(
            url=str(post["url"]),
            fields={str(k): str(v) for k, v in post["fields"].items()},
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_seconds),
        )

    async def presign_download(
        self, key: str, filename: str, content_type: str, expires_seconds: int
    ) -> str:
        safe_name = "".join(c for c in filename if c.isalnum() or c in "._- ")[:150] or "file"

        def call() -> str:
            return self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    "ResponseContentDisposition": f'attachment; filename="{safe_name}"',
                    "ResponseContentType": content_type,
                },
                ExpiresIn=expires_seconds,
            )

        return await asyncio.to_thread(call)

    async def head(self, key: str) -> ObjectInfo | None:
        def call() -> ObjectInfo | None:
            try:
                resp = self._client.head_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                    return None
                raise
            return ObjectInfo(size=resp["ContentLength"], content_type=resp.get("ContentType"))

        return await asyncio.to_thread(call)

    async def read(self, key: str, max_bytes: int) -> bytes:
        def call() -> bytes:
            resp = self._client.get_object(
                Bucket=self._bucket, Key=key, Range=f"bytes=0-{max_bytes - 1}"
            )
            return resp["Body"].read(max_bytes)

        return await asyncio.to_thread(call)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    def ensure_bucket(self) -> None:
        """Local/CI convenience. Real buckets are created by infrastructure code."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            region = self._client.meta.region_name
            if region in (None, "us-east-1"):
                self._client.create_bucket(Bucket=self._bucket)
            else:
                self._client.create_bucket(
                    Bucket=self._bucket,
                    CreateBucketConfiguration={"LocationConstraint": region},  # type: ignore[typeddict-item]
                )

    async def put_once(self, key: str, data: bytes, content_type: str) -> None:
        """Write a new object; never overwrite one (raw payloads are evidence). S3 checks
        the SHA-256 on arrival."""
        checksum = base64.b64encode(hashlib.sha256(data).digest()).decode()

        def call() -> None:
            try:
                self._client.put_object(
                    Bucket=self._bucket,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                    ChecksumSHA256=checksum,
                    IfNoneMatch="*",
                )
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code")
                if code in {"PreconditionFailed", "ConditionalRequestConflict"}:
                    raise ObjectExistsError(key) from exc
                raise

        await asyncio.to_thread(call)
