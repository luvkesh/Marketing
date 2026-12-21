"""Kling 3.0 video through the Higgsfield API: requests as the docs give them (estimate
first, idempotency key, start frame uploaded), job states, the download capped and kept to
public https hosts, files deleted after, and never Higgsfield's message."""

import io
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from mos.core.config import Settings
from mos.model_gateway.media import (
    Keyframe,
    MediaRoute,
    VideoRequest,
    build_media_gateway,
)
from mos.model_gateway.providers.higgsfield_media import KLING_3_STD, HiggsfieldMediaProvider
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

KLING = MediaRoute("higgsfield", KLING_3_STD)
PRIVATE_PROMPT = "Slow push in on a jar of mango pickle, the private Diwali offer"
KEY = "kid:ksecret"
JOB = "3f1c2a7e-5b9d-4c1e-8a6f-0d2b4e6a8c10"
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


def jpeg(size: tuple[int, int] = (720, 1280)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (9, 9, 9)).save(out, "JPEG")
    return out.getvalue()


Handler = Callable[[httpx.Request], httpx.Response]


class Fake:
    """Higgsfield as its docs describe it, answering by path."""

    def __init__(self, routes: dict[tuple[str, str], Any]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        found = self.routes.get((request.method, str(request.url)))
        if found is None:
            return httpx.Response(404, json={"detail": "no route"})
        if callable(found):
            return found(request)  # type: ignore[no-any-return]
        status, body = found
        if isinstance(body, bytes):
            return httpx.Response(status, content=body)
        return httpx.Response(status, json=body)

    def provider(self) -> HiggsfieldMediaProvider:
        return HiggsfieldMediaProvider(
            KEY,
            client=lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(self.handle)),
        )

    def sent(self, method: str, url: str) -> httpx.Request:
        return next(r for r in self.requests if (r.method, str(r.url)) == (method, url))


API = "https://api.higgsfield.ai"
QUEUED = {"status": "queued", "request_id": JOB, "status_url": "x", "cancel_url": "y"}


async def test_a_text_video_is_estimated_then_started_with_the_token() -> None:
    fake = Fake(
        {
            ("POST", f"{API}/estimate/kling-video/v3.0/std/text-to-video"): (
                200,
                {"usd": "0.40"},
            ),
            ("POST", f"{API}/kling-video/v3.0/std/text-to-video"): (200, QUEUED),
        }
    )
    job = await fake.provider().start_video(
        KLING, VideoRequest(PRIVATE_PROMPT, aspect_ratio="9:16", seconds=5), "tok-1"
    )
    assert job == JOB
    started = fake.sent("POST", f"{API}/kling-video/v3.0/std/text-to-video")
    assert started.headers["Authorization"] == "Key kid:ksecret"
    assert started.headers["Idempotency-Key"] == "tok-1"
    assert json.loads(started.content) == {
        "prompt": PRIVATE_PROMPT,
        "duration": 5,
        "sound": "off",
        "aspect_ratio": "9:16",
    }
    # The estimate is asked for with the same body.
    estimate = fake.sent("POST", f"{API}/estimate/kling-video/v3.0/std/text-to-video")
    assert json.loads(estimate.content) == json.loads(started.content)


async def test_a_start_frame_is_uploaded_and_sent_by_its_public_url() -> None:
    upload = "https://uploads.example-cdn.com/put/abc?sig=1"
    public = "https://files.example-cdn.com/abc.jpg"
    put_bodies: list[bytes] = []

    def put(request: httpx.Request) -> httpx.Response:
        assert "Authorization" not in request.headers
        put_bodies.append(request.content)
        return httpx.Response(200)

    fake = Fake(
        {
            ("POST", f"{API}/files/generate-upload-url"): (
                200,
                {"upload_url": upload, "public_url": public},
            ),
            ("PUT", upload): put,
            ("POST", f"{API}/estimate/kling-video/v3.0/std/image-to-video"): (
                200,
                {"usd": "0.9"},
            ),
            ("POST", f"{API}/kling-video/v3.0/std/image-to-video"): (200, QUEUED),
        }
    )
    frame = jpeg()
    request = VideoRequest(
        "Steam rises", seconds=9, start_frame=Keyframe(frame, "image/jpeg", 720, 1280)
    )
    assert await fake.provider().start_video(KLING, request, "tok-2") == JOB
    assert put_bodies == [frame]
    assert json.loads(fake.sent("POST", f"{API}/files/generate-upload-url").content) == {
        "content_type": "image/jpeg"
    }
    body = json.loads(fake.sent("POST", f"{API}/kling-video/v3.0/std/image-to-video").content)
    assert body == {"prompt": "Steam rises", "duration": 9, "sound": "off", "image_url": public}


async def test_an_estimate_above_the_price_table_starts_nothing_here() -> None:
    fake = Fake(
        {
            ("POST", f"{API}/estimate/kling-video/v3.0/std/text-to-video"): (
                200,
                {"usd": "0.61"},
            ),
        }
    )
    with pytest.raises(ProviderUnavailableError, match="price_changed"):
        await fake.provider().start_video(KLING, VideoRequest("A", seconds=5), "t")
    assert [r.url.path for r in fake.requests] == ["/estimate/kling-video/v3.0/std/text-to-video"]


async def test_shapes_kling_does_not_make_go_to_the_next_route() -> None:
    fake = Fake({})
    with pytest.raises(ProviderUnavailableError, match="unsupported_aspect"):
        await fake.provider().start_video(KLING, VideoRequest("A", aspect_ratio="21:9"), "t")
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await fake.provider().start_video(MediaRoute("higgsfield", "x"), VideoRequest("A"), "t")
    assert fake.requests == []
    with pytest.raises(ValueError, match="key id"):
        HiggsfieldMediaProvider("no-secret")


@pytest.mark.parametrize(
    ("status", "state", "kind"),
    [
        ("queued", "running", None),
        ("in_progress", "running", None),
        ("completed", "succeeded", None),
        ("nsfw", "failed", "content_filtered"),
        ("failed", "failed", "video_failed"),
        ("canceled", "failed", "video_failed"),
    ],
)
async def test_job_states(status: str, state: str, kind: str | None) -> None:
    fake = Fake({("GET", f"{API}/requests/{JOB}/status"): (200, {"status": status})})
    found = await fake.provider().video_state(KLING, JOB)
    assert (found.state, found.error_kind) == (state, kind)


async def test_a_made_video_is_downloaded_capped_and_then_deleted() -> None:
    url = "https://cdn.higgsfield-files.example.com/v/abc.mp4"
    done = {"status": "completed", "request_id": JOB, "video": {"url": url}}
    fake = Fake(
        {
            ("GET", f"{API}/requests/{JOB}/status"): (200, done),
            ("GET", url): (200, MP4),
            ("DELETE", f"{API}/requests/{JOB}"): (204, b""),
        }
    )
    provider = fake.provider()
    made = await provider.fetch_video(KLING, JOB, 1_000)
    assert (made.content, made.mime, made.provider_request_id) == (MP4, "video/mp4", JOB)
    download = fake.sent("GET", url)
    assert "Authorization" not in download.headers
    with pytest.raises(ProviderRejectedError, match="too_large"):
        await provider.fetch_video(KLING, JOB, 10)
    await provider.discard_video(KLING, JOB)
    assert fake.sent("DELETE", f"{API}/requests/{JOB}")


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.example.com/a.mp4",
        "https://169.254.169.254/latest/meta-data",
        "https://localhost/a.mp4",
        "https://user:pw@cdn.example.com/a.mp4",
        "https://intranet/a.mp4",
    ],
)
async def test_a_video_is_only_fetched_from_a_public_https_host(url: str) -> None:
    done = {"status": "completed", "video": {"url": url}}
    fake = Fake({("GET", f"{API}/requests/{JOB}/status"): (200, done)})
    with pytest.raises(ProviderRejectedError, match="bad_output"):
        await fake.provider().fetch_video(KLING, JOB, 1_000)
    assert len(fake.requests) == 1


async def test_job_ids_stay_one_path_segment() -> None:
    with pytest.raises(ProviderRejectedError, match="bad_job"):
        await Fake({}).provider().video_state(KLING, "../files")


@pytest.mark.parametrize(
    ("status", "error", "kind"),
    [
        (429, ProviderUnavailableError, "rate_limited"),
        (402, ProviderUnavailableError, "no_balance"),
        (401, ProviderUnavailableError, "access_denied"),
        (503, ProviderUnavailableError, "overloaded"),
        (422, ProviderRejectedError, "invalid_request"),
    ],
)
async def test_errors_become_the_gateways_without_the_prompt(
    status: int, error: type[Exception], kind: str
) -> None:
    body = {"detail": f"bad prompt: {PRIVATE_PROMPT}"}
    fake = Fake({("POST", f"{API}/estimate/kling-video/v3.0/std/text-to-video"): (status, body)})
    with pytest.raises(error) as raised:
        await fake.provider().start_video(KLING, VideoRequest(PRIVATE_PROMPT), "t")
    assert raised.value.kind == kind  # type: ignore[attr-defined]
    assert "private" not in str(raised.value)


def test_kling_goes_in_front_of_luma_when_a_key_is_set() -> None:
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
        media_provider="bedrock",
        media_video_output_uri="s3://mos-videos/videos",
    )
    plain = build_media_gateway(hosted)
    assert plain is not None
    assert plain.video_routes == (MediaRoute("bedrock", "luma.ray-v2:0"),)
    gateway = build_media_gateway(
        hosted.model_copy(update={"media_higgsfield_api_key": SecretStr(KEY)})
    )
    assert gateway is not None
    assert gateway.video_routes == (KLING, MediaRoute("bedrock", "luma.ray-v2:0"))
    # 5 seconds at $0.112.
    assert gateway.video_cost(KLING, VideoRequest("A", seconds=5)) == 560_000_000
    assert "commercial" in gateway.terms(KLING)
    # Without Luma's output bucket, Kling still makes video.
    no_bucket = hosted.model_copy(
        update={"media_video_output_uri": None, "media_higgsfield_api_key": SecretStr(KEY)}
    )
    only = build_media_gateway(no_bucket)
    assert only is not None
    assert only.video_routes == (KLING,)
