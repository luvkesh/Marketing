"""Video from Kling 3.0 through the Higgsfield API, in front of Luma Ray2 on Bedrock.

The owner asked on 2026-12-20 for media made with top-end models and named Higgsfield.
Higgsfield's one API serves many video models (Kling, Seedance, Wan, ...); Kling 3.0
Standard is routed first (``kling-video/v3.0/std``), text to video or, with a start
frame, image to video. Luma Ray2 on Bedrock stays as the backup. The provider is on only
when ``MOS_MEDIA_HIGGSFIELD_API_KEY`` is set (``<key id>:<key secret>``).

Docs read 2026-12-20 (https://docs.higgsfield.ai, its llms-full.txt and the model pages):
- Base URL ``https://api.higgsfield.ai``; header ``Authorization: Key <id>:<secret>``.
- Submit ``POST /<model id>`` with ``Idempotency-Key`` (1 to 255 visible ASCII
  characters; the same key returns the original request, different parameters give 422).
  The answer has ``status``, ``request_id``, ``status_url`` and ``cancel_url``.
- Kling 3.0 Standard: ``/kling-video/v3.0/std/text-to-video`` takes ``prompt`` (at most
  2,500 characters), ``duration`` 3 to 15 (default 5), ``aspect_ratio`` 16:9, 9:16 or 1:1,
  ``sound`` on or off (default on), ``cfg_scale``; ``/kling-video/v3.0/std/image-to-video``
  takes ``image_url`` (a public URL) instead of ``aspect_ratio``.
- ``GET /requests/{id}/status``: ``queued``, ``in_progress``, ``completed``, ``failed``,
  ``nsfw``, ``canceled``; a finished video is ``video.url`` with ``expires_at``.
  ``DELETE /requests/{id}`` removes a finished request's files at once (otherwise kept
  seven days).
- A start frame is uploaded with ``POST /files/generate-upload-url`` (``content_type``),
  which answers ``upload_url`` (PUT the file, valid one hour) and ``public_url``.
- ``POST /estimate/{model}`` answers what a request would cost (``{"usd": "0.094"}``).
- Prices: https://higgsfield.ai/higgsfield-api lists Kling 3.0 at $0.0714 a second and
  https://higgsfield.ai/blog/higgsfield-api at $0.112 a second (both read 2026-12-20,
  neither naming the tier). The price table takes the higher one, and every start first
  asks ``/estimate``: a video estimated above the table's price is not started here and
  goes to the next route, so the ledger never shows less than was paid.
- Failed requests are not charged; content made through the API may be used in
  commercial products and ads (https://higgsfield.ai/blog/higgsfield-api).

Videos are asked for without sound (``sound`` off), like Luma's. Kling 3.0 Standard has
one resolution, so 540p and 720p requests both get it. A start frame is uploaded to
Higgsfield's storage and is reachable by its public URL until Higgsfield deletes it.
Prompts leave India. Higgsfield's messages are never stored (they can quote the prompt).

Talking clips ("Starring You", ADR-045, read 2026-12-28): Higgsfield Speak v2 makes the
person in a picture say a voice-over, lips in time. The official SDK
(https://github.com/higgsfield-ai/higgsfield-js, README and src/v2/types.ts) calls it
``POST /v1/speak/higgsfield`` with ``{"params": {"input_image": {"type": "image_url",
"image_url": ...}, "input_audio": {"type": "audio_url", "audio_url": ...}, "prompt",
"quality": "mid" | "high", "duration": 5 | 10 | 15}}``, audio as WAV only, headers
``hf-api-key`` and ``hf-secret``; the answer is a job set (``id``, ``jobs[].status``,
``jobs[].results.raw.url``) checked at ``GET /v1/job-sets/{id}``. The picture and the voice
are uploaded as above (``/files/generate-upload-url`` takes ``audio/wav``,
docs.higgsfield.ai/docs/concepts/file-uploads). Price (docs.higgsfield.ai/pricing): mid
quality $0.69 for 5 s, $1.38 for 10 s, $2.06 for 15 s; the table charges $0.138 a second.
Higgsfield keeps inputs and outputs seven days and removes uploads within seven days
(docs.higgsfield.ai/docs/enterprise/data-retention); a v1 job set has no delete call.
"""

import ipaddress
import json
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from mos.model_gateway.media import (
    GeneratedImage,
    GeneratedVideo,
    ImageRequest,
    MediaRoute,
    VideoJobState,
    VideoRequest,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

BASE_URL: Final = "https://api.higgsfield.ai"
KLING_3_STD: Final = "kling-video/v3.0/std"
VIDEO_MODELS: Final = (KLING_3_STD,)
SPEAK_V2: Final = "higgsfield-speak-v2"
TALKING_MODELS: Final = (SPEAK_V2,)
SPEAK_PATH: Final = "/v1/speak/higgsfield"
SPEAK_JOB: Final = "speak-"
ASPECT_RATIOS: Final = frozenset({"16:9", "9:16", "1:1"})
MAX_PROMPT: Final = 2_500
# The price table's price per second (media_prices.v5.yaml and later); a higher estimate is refused.
PRICE_PER_SECOND: Final = {KLING_3_STD: Decimal("0.112")}
TIMEOUT: Final = httpx.Timeout(60.0, connect=10.0)
DOWNLOAD_TIMEOUT: Final = httpx.Timeout(300.0, connect=10.0)
RUNNING: Final = frozenset({"queued", "in_progress"})
UNAVAILABLE: Final = {
    401: "access_denied",
    402: "no_balance",
    403: "access_denied",
    404: "not_found",
    408: "timeout",
    409: "conflict",
    429: "rate_limited",
    500: "server_error",
    502: "server_error",
    503: "overloaded",
    504: "timeout",
}
TERMS: Final = (
    "Made with Kling 3.0 through the Higgsfield API under Higgsfield's Terms of Use, which "
    "allow content made through the API in commercial products and ads."
)

ClientFactory = Callable[[httpx.Timeout], httpx.AsyncClient]


def _default_client(timeout: httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


class HiggsfieldMediaProvider:
    name = "higgsfield"
    terms = TERMS

    def __init__(self, api_key: str, *, client: ClientFactory = _default_client) -> None:
        key_id, _, secret = api_key.partition(":")
        if not key_id or not secret:
            raise ValueError("the Higgsfield key is '<key id>:<key secret>'")
        self._auth = f"Key {key_id}:{secret}"
        self._key_id, self._secret = key_id, secret
        self._client = client

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        """Pictures are not routed here (Nano Banana and Stability make them)."""
        raise ProviderRejectedError("unsupported_model", route.model)

    # --- video ---------------------------------------------------------------------------

    async def start_video(self, route: MediaRoute, request: VideoRequest, token: str) -> str:
        if route.model in TALKING_MODELS:
            return await self._start_talking(request)
        if route.model not in VIDEO_MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        if len(request.prompt) > MAX_PROMPT:
            raise ProviderUnavailableError("prompt_too_long", f"{len(request.prompt)} chars")
        body: dict[str, Any] = {
            "prompt": request.prompt,
            "duration": request.seconds,
            "sound": "off",
        }
        if request.start_frame is not None:
            endpoint = f"{route.model}/image-to-video"
            body["image_url"] = await self._upload(
                request.start_frame.content, request.start_frame.mime
            )
        else:
            if request.aspect_ratio not in ASPECT_RATIOS:
                raise ProviderUnavailableError("unsupported_aspect", request.aspect_ratio)
            endpoint = f"{route.model}/text-to-video"
            body["aspect_ratio"] = request.aspect_ratio
        await self._check_estimate(route, endpoint, body, request.seconds)
        answer = await self._call(
            "POST", f"/{endpoint}", json_body=body, headers={"Idempotency-Key": token}
        )
        request_id = answer.get("request_id")
        if not isinstance(request_id, str) or not request_id or len(request_id) > 200:
            raise ProviderUnavailableError("bad_answer", "no request id")
        return request_id

    async def video_state(self, route: MediaRoute, job: str) -> VideoJobState:
        if job.startswith(SPEAK_JOB):
            status, _ = await self._job_set(job)
        else:
            answer = await self._call("GET", f"/requests/{_job(job)}/status")
            status = str(answer.get("status") or "")
        if status in RUNNING:
            return VideoJobState("running")
        if status == "completed":
            return VideoJobState("succeeded")
        if status == "nsfw":
            return VideoJobState("failed", "content_filtered", "the provider refused the video")
        if status in {"failed", "canceled"}:
            return VideoJobState("failed", "video_failed", f"the provider ended it ({status})")
        raise ProviderUnavailableError("bad_answer", f"unknown status {status[:40]}")

    async def fetch_video(self, route: MediaRoute, job: str, max_bytes: int) -> GeneratedVideo:
        if job.startswith(SPEAK_JOB):
            status, url = await self._job_set(job)
            if status != "completed" or url is None:
                raise ProviderUnavailableError("no_output", "the video is not ready")
        else:
            answer = await self._call("GET", f"/requests/{_job(job)}/status")
            video = answer.get("video") or {}
            url = video.get("url") if isinstance(video, dict) else None
            if answer.get("status") != "completed" or not isinstance(url, str):
                raise ProviderUnavailableError("no_output", "the video is not ready")
        if not _public_https(url):
            raise ProviderRejectedError("bad_output", "the video is not on a public https host")
        try:
            async with (
                self._client(DOWNLOAD_TIMEOUT) as client,
                client.stream("GET", url) as response,
            ):
                if response.status_code != 200:
                    raise ProviderUnavailableError("no_output", f"{response.status_code}")
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ProviderRejectedError("too_large", "over the size limit")
                    chunks.append(chunk)
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "the download took too long") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        return GeneratedVideo(b"".join(chunks), "video/mp4", job[:200])

    async def discard_video(self, route: MediaRoute, job: str) -> None:
        if job.startswith(SPEAK_JOB):
            return  # a v1 job set has no delete call; Higgsfield removes it within 7 days
        await self._call("DELETE", f"/requests/{_job(job)}", expect_body=False)

    # --- talking clips -------------------------------------------------------------------

    async def _start_talking(self, request: VideoRequest) -> str:
        if request.speech is None or request.start_frame is None:
            raise ProviderRejectedError(
                "invalid_request", "a talking clip needs a face and a voice"
            )
        image = await self._upload(request.start_frame.content, request.start_frame.mime)
        audio = await self._upload(request.speech.content, request.speech.mime)
        params: dict[str, Any] = {
            "input_image": {"type": "image_url", "image_url": image},
            "input_audio": {"type": "audio_url", "audio_url": audio},
            "prompt": request.prompt[:MAX_PROMPT],
            "quality": "mid",
            "duration": request.seconds,
        }
        answer = await self._call("POST", SPEAK_PATH, json_body={"params": params}, v1=True)
        job_set = answer.get("id")
        if not isinstance(job_set, str) or not job_set or len(job_set) > 190:
            raise ProviderUnavailableError("bad_answer", "no job set id")
        return SPEAK_JOB + _job(job_set)

    async def _job_set(self, job: str) -> tuple[str, str | None]:
        """The job set's status (completed, failed, nsfw, canceled, queued, in_progress)
        and, once completed, the video's URL."""
        job_set = _job(job.removeprefix(SPEAK_JOB))
        answer = await self._call("GET", f"/v1/job-sets/{job_set}", v1=True)
        jobs = answer.get("jobs")
        if not isinstance(jobs, list) or not jobs or not isinstance(jobs[0], dict):
            raise ProviderUnavailableError("bad_answer", "no jobs")
        first = jobs[0]
        status = str(first.get("status") or "")
        results = first.get("results") or {}
        raw = results.get("raw") if isinstance(results, dict) else None
        url = raw.get("url") if isinstance(raw, dict) else None
        return status, url if isinstance(url, str) else None

    # --- helpers -------------------------------------------------------------------------

    async def _upload(self, content: bytes, mime: str) -> str:
        answer = await self._call(
            "POST", "/files/generate-upload-url", json_body={"content_type": mime}
        )
        upload, public = answer.get("upload_url"), answer.get("public_url")
        if not (isinstance(upload, str) and isinstance(public, str)):
            raise ProviderUnavailableError("bad_answer", "no upload URL")
        if not (_public_https(upload) and _public_https(public)):
            raise ProviderRejectedError("bad_upload", "the upload URL is not https")
        try:
            async with self._client(TIMEOUT) as client:
                # A presigned URL: no Higgsfield key is sent to it.
                put = await client.put(upload, content=content, headers={"Content-Type": mime})
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "the upload took too long") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        if put.status_code not in (200, 201, 204):
            raise ProviderUnavailableError("upload_failed", f"{put.status_code}")
        return public

    async def _check_estimate(
        self, route: MediaRoute, endpoint: str, body: dict[str, Any], seconds: int
    ) -> None:
        answer = await self._call("POST", f"/estimate/{endpoint}", json_body=body)
        try:
            usd = Decimal(str(answer.get("usd")))
        except InvalidOperation:
            raise ProviderUnavailableError("bad_answer", "no estimate") from None
        if not usd.is_finite() or usd < 0:
            raise ProviderUnavailableError("bad_answer", "no estimate")
        if usd > PRICE_PER_SECOND[route.model] * seconds:
            # The published price went up: start nothing here until the table is updated.
            raise ProviderUnavailableError("price_changed", f"estimate {usd} USD")

    async def _call(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        expect_body: bool = True,
        v1: bool = False,
    ) -> dict[str, Any]:
        # The v1 endpoints (Speak) take the key in two headers, the newer ones in one.
        auth = (
            {"hf-api-key": self._key_id, "hf-secret": self._secret}
            if v1
            else {"Authorization": self._auth}
        )
        sent = {**auth, "Accept": "application/json", **(headers or {})}
        try:
            async with self._client(TIMEOUT) as client:
                response = await client.request(
                    method, f"{BASE_URL}{path}", json=json_body, headers=sent
                )
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "no answer in time") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        status = response.status_code
        if status >= 300:
            if status in UNAVAILABLE:
                raise ProviderUnavailableError(UNAVAILABLE[status], f"{status}")
            kind = "invalid_request" if status in (400, 422) else "refused"
            raise ProviderRejectedError(kind, f"{status}")
        if not expect_body:
            return {}
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            raise ProviderUnavailableError("bad_answer", "the answer is not JSON") from None
        if not isinstance(data, dict):
            raise ProviderUnavailableError("bad_answer", "the answer is not an object")
        return data


def _job(job: str) -> str:
    """The request id, checked so it is only ever one path segment."""
    if not job or len(job) > 200 or not all(c.isalnum() or c in "-_" for c in job):
        raise ProviderRejectedError("bad_job", "not a Higgsfield request id")
    return job


def _public_https(url: str) -> bool:
    """An https URL on a named host: no address literals, no localhost, no credentials."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if host == "localhost" or host.endswith((".localhost", ".internal", ".local")):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return False
