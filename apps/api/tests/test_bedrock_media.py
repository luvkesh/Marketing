"""Stability AI images on Amazon Bedrock (OD-16): the request body the docs give, the
answer read back, filtered prompts refused, and AWS errors turned into the gateway's
unavailable or rejected, without the prompt."""

import base64
import io
import json
from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from PIL import Image

from mos.model_gateway.media import ImageRequest, MediaRoute
from mos.model_gateway.providers.bedrock_media import (
    IMAGE_CORE,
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
