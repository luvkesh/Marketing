"""The guide videos: the manifest ``tools/video`` publishes, and short-lived links to the
files. The videos are product content for every business (not tenant data), kept in their
own bucket (``guide_videos_bucket``), written only by the Videos workflow."""

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

if TYPE_CHECKING:
    from mos.core.config import Settings

MANIFEST_KEY = "manifest.json"
CACHE_SECONDS = 120
LINK_SECONDS = 3 * 3600
LANGUAGE_NAMES = {
    "en": "English",
    "hi": "हिन्दी",
    "es": "Español",
    "fr": "Français",
    "it": "Italiano",
    "pt": "Português",
    "ja": "日本語",
    "zh": "中文",
}


@dataclass(frozen=True)
class Manifest:
    videos: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Why there are no videos: not_set_up (no bucket configured), unreachable, or None.
    unavailable: str | None = None


class GuideVideos:
    def __init__(self, client: Any, bucket: str | None) -> None:
        self._client = client
        self._bucket = bucket
        self._cached: tuple[float, Manifest] | None = None

    @classmethod
    def from_settings(cls, settings: "Settings") -> "GuideVideos":
        if not settings.guide_videos_bucket:
            return cls(None, None)
        secret = settings.s3_secret_access_key
        client = boto3.client(
            "s3",
            region_name=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=secret.get_secret_value() if secret else None,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return cls(client, settings.guide_videos_bucket)

    async def manifest(self) -> Manifest:
        if self._bucket is None:
            return Manifest(unavailable="not_set_up")
        now = time.monotonic()
        if self._cached and now - self._cached[0] < CACHE_SECONDS:
            return self._cached[1]

        def call() -> Manifest:
            try:
                body = self._client.get_object(Bucket=self._bucket, Key=MANIFEST_KEY)["Body"]
                data = json.loads(body.read(5_000_000))
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey"}:
                    return Manifest()  # nothing built yet
                return Manifest(unavailable="unreachable")
            except (BotoCoreError, ValueError):
                return Manifest(unavailable="unreachable")
            videos = {
                str(v["id"]): v
                for v in data.get("videos", [])
                if isinstance(v, dict) and v.get("id") and v.get("path")
            }
            return Manifest(videos)

        found = await asyncio.to_thread(call)
        if found.unavailable is None:
            self._cached = (now, found)
        return found

    async def link(self, key: str, content_type: str, download_as: str | None = None) -> str:
        """A short-lived link to a file; with ``download_as`` the browser saves it under that
        name instead of playing it."""
        if self._bucket is None:
            raise RuntimeError("no guide videos bucket is set")
        params = {"Bucket": self._bucket, "Key": key, "ResponseContentType": content_type}
        if download_as is not None:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_as}"'

        def call() -> str:
            return str(
                self._client.generate_presigned_url(
                    "get_object",
                    Params=params,
                    ExpiresIn=LINK_SECONDS,
                )
            )

        return await asyncio.to_thread(call)
