"""Stability AI images on Amazon Bedrock (OD-16): the request body the docs give, the
answer read back, filtered prompts refused, and AWS errors turned into the gateway's
unavailable or rejected, without the prompt."""

import base64
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from PIL import Image

from mos.model_gateway.media import (
    EditRequest,
    ImageRequest,
    Keyframe,
    MediaRoute,
    SourceImage,
    VideoRequest,
)
from mos.model_gateway.providers.bedrock_media import (
    IMAGE_CORE,
    INPAINT,
    RAY2,
    REMOVE_BACKGROUND,
    SD35_LARGE,
    BedrockMediaProvider,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

ROUTE = MediaRoute("bedrock", SD35_LARGE)
PRIVATE_PROMPT = "Misty hills at dawn, the private launch offer"


def png(width: int = 896, height: int = 1120) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(out, "PNG")
    return out.getvalue()


def answer(body: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(body).encode()
    return {
        "body": StreamingBody(io.BytesIO(raw), len(raw)),
        "contentType": "application/json",
        "ResponseMetadata": {"RequestId": "req-123", "HTTPStatusCode": 200},
    }


@pytest.fixture
def stubbed() -> Iterator[tuple[BedrockMediaProvider, Stubber]]:
    client = boto3.client(
        "bedrock-runtime",
        region_name="us-west-2",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 (a stubbed client)
    )
    with Stubber(client) as stub:
        yield BedrockMediaProvider(client), stub
        stub.assert_no_pending_responses()


async def test_an_image_is_asked_for_as_the_docs_say_and_read_back(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, stub = stubbed
    image = png()
    stub.add_response(
        "invoke_model",
        answer(
            {"seeds": [7], "finish_reasons": [None], "images": [base64.b64encode(image).decode()]}
        ),
        {
            "modelId": SD35_LARGE,
            "body": json.dumps(
                {
                    "prompt": PRIVATE_PROMPT,
                    "aspect_ratio": "4:5",
                    "seed": 7,
                    "output_format": "png",
                    "negative_prompt": "text, watermark",
                }
            ),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    made = await provider.image(
        ROUTE,
        ImageRequest(PRIVATE_PROMPT, aspect_ratio="4:5", seed=7, negative_prompt="text, watermark"),
    )
    assert (made.content, made.mime, made.width, made.height) == (image, "image/png", 896, 1120)
    assert made.provider_request_id == "req-123"


async def test_no_negative_prompt_is_sent_when_there_is_none(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, stub = stubbed
    out = io.BytesIO()
    Image.new("RGB", (1024, 1024)).save(out, "JPEG")
    stub.add_response(
        "invoke_model",
        answer({"finish_reasons": [None], "images": [base64.b64encode(out.getvalue()).decode()]}),
        {
            "modelId": IMAGE_CORE,
            "body": json.dumps(
                {"prompt": "A train", "aspect_ratio": "1:1", "seed": 0, "output_format": "jpeg"}
            ),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    made = await provider.image(
        MediaRoute("bedrock", IMAGE_CORE), ImageRequest("A train", output_format="jpeg")
    )
    assert (made.mime, made.width, made.height) == ("image/jpeg", 1024, 1024)


@pytest.mark.parametrize(
    ("reason", "error", "kind"),
    [
        ("Filter reason: prompt", ProviderRejectedError, "content_filtered"),
        ("Filter reason: output image", ProviderRejectedError, "content_filtered"),
        ("Inference error", ProviderUnavailableError, "model_error"),
    ],
)
async def test_a_filtered_or_failed_image_is_refused(
    stubbed: tuple[BedrockMediaProvider, Stubber],
    reason: str,
    error: type[Exception],
    kind: str,
) -> None:
    provider, stub = stubbed
    stub.add_response("invoke_model", answer({"finish_reasons": [reason]}))
    with pytest.raises(error) as raised:
        await provider.image(ROUTE, ImageRequest(PRIVATE_PROMPT))
    assert raised.value.kind == kind  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("code", "status", "error", "kind"),
    [
        ("ThrottlingException", 429, ProviderUnavailableError, "rate_limited"),
        ("ModelTimeoutException", 408, ProviderUnavailableError, "timeout"),
        ("ModelErrorException", 424, ProviderUnavailableError, "model_error"),
        ("ServiceUnavailableException", 503, ProviderUnavailableError, "overloaded"),
        ("ServiceQuotaExceededException", 400, ProviderUnavailableError, "quota"),
        ("AccessDeniedException", 403, ProviderUnavailableError, "access_denied"),
        ("ValidationException", 400, ProviderRejectedError, "invalid_request"),
    ],
)
async def test_aws_errors_become_the_gateways_without_the_prompt(
    stubbed: tuple[BedrockMediaProvider, Stubber],
    code: str,
    status: int,
    error: type[Exception],
    kind: str,
) -> None:
    provider, stub = stubbed
    stub.add_client_error(
        "invoke_model",
        service_error_code=code,
        service_message=f"Malformed input: {PRIVATE_PROMPT}",
        http_status_code=status,
    )
    with pytest.raises(error) as raised:
        await provider.image(ROUTE, ImageRequest(PRIVATE_PROMPT))
    assert raised.value.kind == kind  # type: ignore[attr-defined]
    assert code in raised.value.detail  # type: ignore[attr-defined]
    assert "private" not in str(raised.value)


async def test_an_answer_without_an_image_is_unavailable(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, stub = stubbed
    stub.add_response("invoke_model", answer({"finish_reasons": [None], "images": []}))
    with pytest.raises(ProviderUnavailableError, match="empty_answer"):
        await provider.image(ROUTE, ImageRequest("A train"))
    stub.add_response(
        "invoke_model", answer({"finish_reasons": [None], "images": ["bm90IGFuIGltYWdl"]})
    )
    with pytest.raises(ProviderUnavailableError, match="could not be read"):
        await provider.image(ROUTE, ImageRequest("A train"))


async def test_other_models_are_refused_before_calling(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, _ = stubbed
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await provider.image(
            MediaRoute("bedrock", "stability.stable-image-ultra-v1:1"), ImageRequest("A")
        )


# --- edits: Stability AI Image Services ----------------------------------------------------


async def test_a_background_is_removed_as_the_docs_say(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, stub = stubbed
    photo = png(800, 600)
    out = io.BytesIO()
    Image.new("RGBA", (800, 600), (0, 0, 0, 0)).save(out, "PNG")
    stub.add_response(
        "invoke_model",
        answer(
            {
                "seeds": [1],
                "finish_reasons": [None],
                "images": [base64.b64encode(out.getvalue()).decode()],
            }
        ),
        {
            "modelId": REMOVE_BACKGROUND,
            "body": json.dumps({"image": base64.b64encode(photo).decode(), "output_format": "png"}),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    made = await provider.edit(
        MediaRoute("bedrock", REMOVE_BACKGROUND),
        EditRequest("remove_background", SourceImage(photo, "image/png", 800, 600)),
    )
    assert (made.content, made.mime, made.width, made.height) == (
        out.getvalue(),
        "image/png",
        800,
        600,
    )


async def test_a_masked_part_is_repainted_as_the_docs_say(
    stubbed: tuple[BedrockMediaProvider, Stubber],
) -> None:
    provider, stub = stubbed
    photo, mask, painted = png(800, 600), png(800, 600), png(800, 600)
    stub.add_response(
        "invoke_model",
        answer({"finish_reasons": [None], "images": [base64.b64encode(painted).decode()]}),
        {
            "modelId": INPAINT,
            "body": json.dumps(
                {
                    "image": base64.b64encode(photo).decode(),
                    "output_format": "png",
                    "prompt": PRIVATE_PROMPT,
                    "mask": base64.b64encode(mask).decode(),
                    "seed": 9,
                    "negative_prompt": "text",
                }
            ),
            "contentType": "application/json",
            "accept": "application/json",
        },
    )
    source = SourceImage(photo, "image/png", 800, 600)
    request = EditRequest(
        "inpaint", source, prompt=PRIVATE_PROMPT, mask=mask, negative_prompt="text", seed=9
    )
    made = await provider.edit(MediaRoute("bedrock", INPAINT), request)
    assert (made.mime, made.width, made.height) == ("image/png", 800, 600)

    # A filtered picture is a refusal; an edit on another operation's model is not sent.
    stub.add_response("invoke_model", answer({"finish_reasons": ["Filter reason: input image"]}))
    with pytest.raises(ProviderRejectedError) as raised:
        await provider.edit(MediaRoute("bedrock", INPAINT), request)
    assert raised.value.kind == "content_filtered"
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await provider.edit(MediaRoute("bedrock", REMOVE_BACKGROUND), request)


# --- video: Luma Ray2 ----------------------------------------------------------------------

RAY2_ROUTE = MediaRoute("bedrock", RAY2)
ARN = "arn:aws:bedrock:us-west-2:123456789012:async-invoke/abc123"


@pytest.fixture
def video() -> Iterator[tuple[BedrockMediaProvider, Stubber, Stubber]]:
    runtime = boto3.client(
        "bedrock-runtime",
        region_name="us-west-2",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 (a stubbed client)
    )
    s3 = boto3.client(
        "s3",
        region_name="us-west-2",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 (a stubbed client)
    )
    with Stubber(runtime) as bedrock, Stubber(s3) as storage:
        yield (
            BedrockMediaProvider(runtime, s3=s3, video_output_uri="s3://mos-videos/out/"),
            bedrock,
            storage,
        )
        bedrock.assert_no_pending_responses()
        storage.assert_no_pending_responses()


async def test_a_video_is_started_as_the_docs_say(
    video: tuple[BedrockMediaProvider, Stubber, Stubber],
) -> None:
    provider, bedrock, _ = video
    frame = png(1024, 1024)
    bedrock.add_response(
        "start_async_invoke",
        {"invocationArn": ARN},
        {
            "clientRequestToken": "job-1",
            "modelId": RAY2,
            "modelInput": {
                "prompt": PRIVATE_PROMPT,
                "aspect_ratio": "9:16",
                "loop": True,
                "duration": "9s",
                "resolution": "540p",
                "keyframes": {
                    "frame0": {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": base64.b64encode(frame).decode(),
                        },
                    }
                },
            },
            "outputDataConfig": {"s3OutputDataConfig": {"s3Uri": "s3://mos-videos/out/job-1"}},
        },
    )
    request = VideoRequest(
        PRIVATE_PROMPT, "9:16", 9, "540p", True, Keyframe(frame, "image/png", 1024, 1024)
    )
    assert await provider.start_video(RAY2_ROUTE, request, "job-1") == f"{ARN} job-1"


@pytest.mark.parametrize(
    ("status", "state"),
    [("InProgress", "running"), ("Completed", "succeeded"), ("Failed", "failed")],
)
async def test_a_jobs_state_is_read_without_its_message(
    video: tuple[BedrockMediaProvider, Stubber, Stubber], status: str, state: str
) -> None:
    provider, bedrock, _ = video
    now = datetime.now(UTC)
    bedrock.add_response(
        "get_async_invoke",
        {
            "invocationArn": ARN,
            "modelArn": f"arn:aws:bedrock:us-west-2::foundation-model/{RAY2}",
            "status": status,
            "failureMessage": f"Bad prompt: {PRIVATE_PROMPT}",
            "submitTime": now,
            "outputDataConfig": {"s3OutputDataConfig": {"s3Uri": "s3://mos-videos/out/job-1"}},
        },
        {"invocationArn": ARN},
    )
    found = await provider.video_state(RAY2_ROUTE, f"{ARN} job-1")
    assert found.state == state
    assert "private" not in (found.detail or "")


async def test_the_made_video_is_fetched_and_then_deleted(
    video: tuple[BedrockMediaProvider, Stubber, Stubber],
) -> None:
    provider, _, storage = video
    clip = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100
    listing = {
        "Contents": [
            {"Key": "out/job-1/manifest.json", "Size": 10},
            {"Key": "out/job-1/output.mp4", "Size": len(clip)},
        ]
    }
    prefix = {"Bucket": "mos-videos", "Prefix": "out/job-1/", "MaxKeys": 50}
    storage.add_response("list_objects_v2", listing, prefix)
    storage.add_response(
        "get_object",
        {"Body": StreamingBody(io.BytesIO(clip), len(clip))},
        {"Bucket": "mos-videos", "Key": "out/job-1/output.mp4"},
    )
    made = await provider.fetch_video(RAY2_ROUTE, f"{ARN} job-1", 10_000)
    assert (made.content, made.mime, made.provider_request_id) == (clip, "video/mp4", "abc123")

    storage.add_response("list_objects_v2", listing, prefix)
    with pytest.raises(ProviderRejectedError, match="too_large"):
        await provider.fetch_video(RAY2_ROUTE, f"{ARN} job-1", 10)

    storage.add_response("list_objects_v2", listing, prefix)
    for key in ("out/job-1/manifest.json", "out/job-1/output.mp4"):
        storage.add_response("delete_object", {}, {"Bucket": "mos-videos", "Key": key})
    await provider.discard_video(RAY2_ROUTE, f"{ARN} job-1")


async def test_video_needs_an_output_location() -> None:
    client = boto3.client("bedrock-runtime", region_name="us-west-2")
    with pytest.raises(ProviderUnavailableError, match="not_configured"):
        await BedrockMediaProvider(client).start_video(RAY2_ROUTE, VideoRequest("A"), "t")
    with pytest.raises(ValueError, match="s3://"):
        BedrockMediaProvider(client, video_output_uri="https://example.com")
