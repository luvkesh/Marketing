"""S3-compatible object storage (AWS S3 in staging/production, MinIO locally).

Browsers upload directly with a presigned POST whose policy pins the key, the content type
and a size range, so file bytes never pass through the API process. The ticket's key is a
staging key (``incoming_key``), never the file's own key: a ticket stays valid for its whole
TTL and can be used again, so the checks run on the staging object and ``keep_checked``
writes the very bytes they read to the file's own key, which no ticket can reach. boto3 is
synchronous, so calls run in a worker thread.
"""

import asyncio
import base64
import hashlib
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import ObjectIdentifierTypeDef

    from mos.core.config import Settings


_NAME_PUNCTUATION = frozenset("._- ()[]+,&'!#@~")
# Joiners and variation selectors: they hold Indic letters and emoji sequences together.
_NAME_JOINERS = frozenset("\u200c\u200d\ufe0e\ufe0f")
_MAX_NAME_CHARS = 150
# A long file is read in parts of this size.
_PART = 8 * 1024 * 1024


def _keeps(char: str) -> bool:
    if char in _NAME_PUNCTUATION or char in _NAME_JOINERS:
        return True
    category = unicodedata.category(char)
    if category[0] in "LMN":
        return True
    # Emoji and other pictographs (So), and skin-tone modifiers (Sk).
    if category in {"So", "Sk"}:
        return True
    # Emoji tag characters (subdivision flags such as Scotland).
    return 0xE0020 <= ord(char) <= 0xE007F


def _extends(char: str) -> bool:
    """True for a character that belongs to the one before it (a mark, joiner or modifier)."""
    if char in _NAME_JOINERS or unicodedata.category(char)[0] == "M":
        return True
    code = ord(char)
    return 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F


def safe_download_name(filename: str) -> str:
    """The name a browser saves a download as.

    Letters, vowel signs and other marks, numbers, joiners and emoji are kept; path separators,
    control characters and anything else is dropped. A long name is cut so that no letter is
    parted from its vowel signs and no emoji sequence is split.
    """
    text = unicodedata.normalize("NFC", filename)
    kept = "".join(c for c in text if _keeps(c)).strip()
    if len(kept) > _MAX_NAME_CHARS:
        end = _MAX_NAME_CHARS
        # Step back while the cut would part a character from the marks, joiners or
        # modifiers that belong to it.
        while end > 0 and (_extends(kept[end]) or kept[end - 1] in _NAME_JOINERS):
            end -= 1
        kept = kept[:end]
    return kept.strip() or "file"


def content_disposition(filename: str) -> str:
    """An attachment header with an ASCII fallback and the full UTF-8 name (RFC 6266/5987)."""
    name = safe_download_name(filename)
    ascii_name = "".join(c for c in name if c.isascii() and c not in {'"', "\\"}).strip()
    if not ascii_name.strip("._- ") or ascii_name.startswith("."):
        _stem, dot, ext = name.rpartition(".")
        ascii_ext = "".join(c for c in ext if c.isascii() and c.isalnum()) if dot else ""
        ascii_name = f"file.{ascii_ext}" if ascii_ext else "file"
    header = f'attachment; filename="{ascii_name}"'
    if name != ascii_name:
        header += f"; filename*=UTF-8''{quote(name, safe='')}"
    return header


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

    async def download_to(self, key: str, path: Path, max_bytes: int) -> int: ...

    async def delete(self, key: str) -> None: ...

    async def put_once(self, key: str, data: bytes, content_type: str) -> None: ...

    async def delete_prefix(self, prefix: str) -> int: ...


class ObjectExistsError(Exception):
    """``put_once`` found an object at the key already; stored objects are never replaced."""


#: Where a browser's upload for a file waits until it is checked (same folder as the file,
#: so a purge of the organization's folders covers it).
INCOMING_SUFFIX = ".incoming"


def incoming_key(key: str) -> str:
    """The staging key an upload ticket for ``key`` writes to."""
    return f"{key}{INCOMING_SUFFIX}"


async def uploaded_key(store: ObjectStore, key: str) -> str | None:
    """Where the bytes waiting for checks are: the staging key a browser's ticket writes to,
    or ``key`` itself for a file the server wrote (generated media, copies) or one uploaded
    before tickets moved to staging keys. ``None`` when neither holds an object."""
    staging = incoming_key(key)
    if await store.head(staging) is not None:
        return staging
    if await store.head(key) is not None:
        return key
    return None


async def keep_checked(
    store: ObjectStore, source: str, key: str, data: bytes, content_type: str
) -> None:
    """Writes the bytes the checks read (``data``, read from ``source``) to the file's own
    ``key``, so what is served is what was checked whatever reaches the staging key later.
    Callers hold the file's row in its checking state, so no reader uses ``key`` yet and a
    leftover from a crashed earlier try may be replaced. The staging object is deleted by the
    caller once the outcome is saved."""
    if source == key:
        return
    await store.delete(key)
    await store.put_once(key, data, content_type)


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
        disposition = content_disposition(filename)

        def call() -> str:
            return self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": key,
                    "ResponseContentDisposition": disposition,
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

    async def download_to(self, key: str, path: Path, max_bytes: int) -> int:
        """Writes the object to ``path`` in parts, never holding it whole in memory (a long
        video); at most ``max_bytes`` are written. Returns how many were."""

        def call() -> int:
            resp = self._client.get_object(
                Bucket=self._bucket, Key=key, Range=f"bytes=0-{max_bytes - 1}"
            )
            body = resp["Body"]
            written = 0
            with path.open("wb") as out:
                while written < max_bytes:
                    part = body.read(min(_PART, max_bytes - written))
                    if not part:
                        break
                    out.write(part)
                    written += len(part)
            return written

        return await asyncio.to_thread(call)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def delete_prefix(self, prefix: str) -> int:
        """Deletes every object under ``prefix`` (the purge's sweep, for objects no row refers
        to); returns how many there were. Only one organization's whole folder
        (``<area>/<id>/``) is accepted, never the bucket or a top folder."""
        parts = prefix.split("/")
        if len(parts) != 3 or not all(parts[:2]) or parts[2]:
            raise ValueError(f"not a folder prefix: {prefix!r}")

        def call() -> int:
            deleted = 0
            while True:
                listed = self._client.list_objects_v2(
                    Bucket=self._bucket, Prefix=prefix, MaxKeys=1000
                )
                objects: list[ObjectIdentifierTypeDef] = [
                    {"Key": o["Key"]} for o in listed.get("Contents", [])
                ]
                if not objects:
                    return deleted
                resp = self._client.delete_objects(
                    Bucket=self._bucket,
                    Delete={"Objects": objects, "Quiet": True},
                )
                if resp.get("Errors"):
                    first = resp["Errors"][0]
                    raise RuntimeError(f"could not delete {first.get('Key')}: {first.get('Code')}")
                deleted += len(objects)

        return await asyncio.to_thread(call)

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
