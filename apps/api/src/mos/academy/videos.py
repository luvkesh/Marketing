"""The guide videos: the manifest ``tools/video`` publishes, and short-lived links to the
files. The videos are product content for every business (not tenant data), kept in their
own bucket (``guide_videos_bucket``), written only by the Videos and Films workflows."""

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
# A link is handed out again, unchanged, for this long: the browser's cache keys on the
# address, so a poster or film seen a minute ago comes from the cache instead of the network.
# Every link still has at least LINK_SECONDS - REUSE_SECONDS (2 h) to run when it is given.
REUSE_SECONDS = 3600
# How long the browser may keep a file (the film and posters are the same for every business,
# and a new build writes a new path).
BROWSER_CACHE = f"private, max-age={LINK_SECONDS - REUSE_SECONDS}"
# How long a file is taken to be there (or not) once checked.
EXISTS_SECONDS = 300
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
        self._links: dict[tuple[str, str, str | None], tuple[float, str]] = {}
        self._exists: dict[str, tuple[float, bool]] = {}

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
        now = time.monotonic()
        cache_key = (key, content_type, download_as)
        kept = self._links.get(cache_key)
        if kept and now - kept[0] < REUSE_SECONDS:
            return kept[1]
        params = {
            "Bucket": self._bucket,
            "Key": key,
            "ResponseContentType": content_type,
            "ResponseCacheControl": BROWSER_CACHE,
        }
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

        url = await asyncio.to_thread(call)
        self._links[cache_key] = (now, url)
        return url

    async def exists(self, keys: list[str]) -> dict[str, bool]:
        """Whether each file is in the bucket and readable with the API's own credentials (the
        ones its links are signed with): a file listed in the manifest may be missing after a
        partial upload, and its link would only answer 403."""
        if self._bucket is None:
            return dict.fromkeys(keys, False)
        now = time.monotonic()
        found: dict[str, bool] = {}
        ask: list[str] = []
        for key in dict.fromkeys(keys):
            kept = self._exists.get(key)
            if kept and now - kept[0] < EXISTS_SECONDS:
                found[key] = kept[1]
            else:
                ask.append(key)

        def head(key: str) -> bool | None:
            try:
                self._client.head_object(Bucket=self._bucket, Key=key)
            except ClientError:
                return False  # 404, or 403 for a file the links could not read either
            except BotoCoreError:
                return None  # storage not answering: not known, so not held against the file
            return True

        answers = await asyncio.gather(*(asyncio.to_thread(head, key) for key in ask))
        for key, there in zip(ask, answers, strict=True):
            if there is not None:
                self._exists[key] = (now, there)
            found[key] = there is not False
        return found

    async def usable(self, manifest: Manifest) -> Manifest:
        """The manifest with only what can really be played: each video keeps the languages
        whose film is in the bucket (a video with none is left out), and ``has_poster`` says
        whether its poster is there. The same for the copies made for phones held upright
        (``tall``, the languages that have one, and ``has_tall_poster``)."""
        keys = [
            f"{v['path']}/{name}"
            for v in manifest.videos.values()
            for name in (
                *(f"{lang}.mp4" for lang in v.get("languages", [])),
                "poster.jpg",
                *(f"{lang}.tall.mp4" for lang in v.get("tall", [])),
                *(["poster.tall.jpg"] if v.get("tall") else []),
            )
        ]
        there = await self.exists(keys)
        videos: dict[str, dict[str, Any]] = {}
        for vid, v in manifest.videos.items():
            langs = [lang for lang in v.get("languages", []) if there[f"{v['path']}/{lang}.mp4"]]
            tall = [x for x in v.get("tall", []) if there[f"{v['path']}/{x}.tall.mp4"]]
            if langs:
                videos[vid] = {
                    **v,
                    "languages": langs,
                    "has_poster": there[f"{v['path']}/poster.jpg"],
                    "tall": tall,
                    "has_tall_poster": bool(tall) and there[f"{v['path']}/poster.tall.jpg"],
                }
        return Manifest(videos, manifest.unavailable)
