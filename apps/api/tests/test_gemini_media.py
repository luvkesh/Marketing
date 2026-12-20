"""Google's Nano Banana models through the Gemini API: the request the docs give, the
picture read back (thoughts skipped, converted to the format asked for), filtered prompts
refused, outages left to the next route, and never Google's message, which can quote the
prompt."""

import base64
import io
import json
from typing import Any

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from mos.core.config import Settings
from mos.model_gateway.media import (
    EditRequest,
    ImageRequest,
    MediaGateway,
    MediaRoute,
    SourceImage,
    build_media_gateway,
)
from mos.model_gateway.providers.gemini_media import (
    NANO_BANANA_2,
    NANO_BANANA_PRO,
    GeminiMediaProvider,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

PRO = MediaRoute("gemini", NANO_BANANA_PRO)
PRIVATE_PROMPT = "A jar of mango pickle on marble, the private Diwali offer"
KEY = "test-gemini-key"


def picture(fmt: str = "PNG", size: tuple[int, int] = (896, 1152)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 120, 30)).save(out, fmt)
    return out.getvalue()


def answer(parts: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}],
        "responseId": "resp-42",
        **extra,
    }


def inline(content: bytes, mime: str = "image/png", **extra: Any) -> dict[str, Any]:
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(content).decode()}, **extra}


class Recorder:
    def __init__(self, status: int, body: object) -> None:
        self.status, self.body = status, body
        self.requests: list[httpx.Request] = []

    def provider(self) -> GeminiMediaProvider:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if isinstance(self.body, bytes):
                return httpx.Response(self.status, content=self.body)
            return httpx.Response(self.status, json=self.body)

        return GeminiMediaProvider(
            KEY, client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
        )


async def test_a_picture_is_asked_for_as_the_docs_say_and_read_back() -> None:
    made_png = picture()
    thought = inline(picture(size=(64, 64)), thought=True)
    recorder = Recorder(200, answer([{"text": "Here it is"}, thought, inline(made_png)]))
    made = await recorder.provider().image(
        PRO,
        ImageRequest(PRIVATE_PROMPT, aspect_ratio="4:5", seed=7, negative_prompt="text, logos"),
    )
    assert (made.content, made.mime, made.width, made.height) == (
        made_png,
        "image/png",
        896,
        1152,
    )
    assert made.provider_request_id == "resp-42"
    (sent,) = recorder.requests
    assert str(sent.url) == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3-pro-image:generateContent"
    )
    assert sent.headers["x-goog-api-key"] == KEY
    assert "key=" not in str(sent.url)
    assert json.loads(sent.content) == {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": f"{PRIVATE_PROMPT}\n\nDo not include: text, logos"}],
            }
        ],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": "4:5", "imageSize": "1K"},
            "seed": 7,
        },
    }


async def test_a_picture_in_the_other_format_is_converted_and_seed_0_is_not_sent() -> None:
    recorder = Recorder(200, answer([inline(picture("PNG", (1024, 1024)))]))
    made = await recorder.provider().image(
        MediaRoute("gemini", NANO_BANANA_2), ImageRequest("A train", output_format="jpeg")
    )
    assert (made.mime, made.width, made.height) == ("image/jpeg", 1024, 1024)
    assert made.content[:3] == b"\xff\xd8\xff"
    assert "seed" not in json.loads(recorder.requests[0].content)["generationConfig"]


@pytest.mark.parametrize(
    "body",
    [
        {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}},
        {"candidates": [{"finishReason": "IMAGE_SAFETY"}]},
        {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
    ],
)
async def test_a_filtered_prompt_or_picture_is_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ProviderRejectedError) as raised:
        await Recorder(200, body).provider().image(PRO, ImageRequest(PRIVATE_PROMPT))
    assert raised.value.kind == "content_filtered"
    assert "private" not in str(raised.value)


@pytest.mark.parametrize(
    ("status", "error", "kind"),
    [
        (429, ProviderUnavailableError, "rate_limited"),
        (503, ProviderUnavailableError, "overloaded"),
        (500, ProviderUnavailableError, "server_error"),
        (403, ProviderUnavailableError, "access_denied"),
        (404, ProviderUnavailableError, "model_not_found"),
        (400, ProviderRejectedError, "invalid_request"),
    ],
)
async def test_http_errors_become_the_gateways_without_the_prompt(
    status: int, error: type[Exception], kind: str
) -> None:
    body = {"error": {"code": status, "message": f"Bad input: {PRIVATE_PROMPT}"}}
    with pytest.raises(error) as raised:
        await Recorder(status, body).provider().image(PRO, ImageRequest(PRIVATE_PROMPT))
    assert raised.value.kind == kind  # type: ignore[attr-defined]
    assert "private" not in str(raised.value)


@pytest.mark.parametrize(
    "body",
    [
        answer([{"text": "I could not draw that"}]),
        answer([inline(picture(), thought=True)]),
        {"candidates": [{"finishReason": "NO_IMAGE"}]},
        {"candidates": []},
        answer([inline(b"not an image")]),
        answer([inline(picture(), mime="image/gif")]),
        b"<html>not json</html>",
    ],
)
async def test_an_answer_without_a_usable_picture_is_left_to_the_next_route(body: object) -> None:
    with pytest.raises(ProviderUnavailableError):
        await Recorder(200, body).provider().image(PRO, ImageRequest("A train"))


async def test_unsupported_shapes_and_models_are_refused_before_calling() -> None:
    recorder = Recorder(200, {})
    with pytest.raises(ProviderUnavailableError, match="unsupported_aspect"):
        await recorder.provider().image(PRO, ImageRequest("A", aspect_ratio="9:21"))
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await recorder.provider().image(MediaRoute("gemini", "imagen-4"), ImageRequest("A"))
    assert recorder.requests == []
    with pytest.raises(ValueError, match="needs a key"):
        GeminiMediaProvider("")


async def test_a_network_failure_is_unavailable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider = GeminiMediaProvider(
        KEY, client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(fail))
    )
    with pytest.raises(ProviderUnavailableError, match="network"):
        await provider.image(PRO, ImageRequest("A"))


def test_nano_banana_goes_in_front_of_stability_when_a_key_is_set() -> None:
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
        media_provider="bedrock",
    )
    plain = build_media_gateway(hosted)
    assert plain is not None
    assert [r.provider for r in plain.routes] == ["bedrock", "bedrock"]
    gateway = build_media_gateway(
        hosted.model_copy(update={"media_gemini_api_key": SecretStr(KEY)})
    )
    assert isinstance(gateway, MediaGateway)
    assert gateway.routes == (
        MediaRoute("gemini", "gemini-3-pro-image"),
        MediaRoute("gemini", "gemini-3.1-flash-image"),
        MediaRoute("bedrock", "stability.sd3-5-large-v1:0"),
        MediaRoute("bedrock", "stability.stable-image-core-v1:1"),
    )
    assert (gateway.price(gateway.routes[0]), gateway.price(gateway.routes[1])) == (
        134_000_000,
        67_000_000,
    )
    assert "SynthID" in gateway.terms(gateway.routes[0])
    # Scenes around a product are painted by Nano Banana Pro first; cut-outs stay on Bedrock.
    assert gateway.edit_routes("inpaint") == (
        MediaRoute("gemini", "gemini-3-pro-image"),
        MediaRoute("bedrock", "us.stability.stable-image-inpaint-v1:0"),
    )
    assert gateway.edit_routes("remove_background") == (
        MediaRoute("bedrock", "us.stability.stable-image-remove-background-v1:0"),
    )
    # Without Bedrock chosen the key alone turns nothing on.
    off = hosted.model_copy(update={"media_provider": None, "media_gemini_api_key": SecretStr(KEY)})
    assert build_media_gateway(off) is None


def _staged(size: tuple[int, int] = (896, 1120)) -> tuple[bytes, bytes]:
    """A product (a red square) on the neutral canvas, and the mask that keeps it."""
    base = Image.new("RGB", size, (128, 128, 128))
    mask = Image.new("L", size, 255)
    box = (300, 400, 600, 700)
    base.paste((220, 20, 20), box)
    mask.paste(0, box)
    out_base, out_mask = io.BytesIO(), io.BytesIO()
    base.save(out_base, "PNG")
    mask.save(out_mask, "PNG")
    return out_base.getvalue(), out_mask.getvalue()


async def test_a_scene_is_painted_around_the_product_and_the_product_is_put_back() -> None:
    base, mask = _staged()
    # The model answers with a blue picture at another size, product and all repainted.
    painted = io.BytesIO()
    Image.new("RGB", (928, 1152), (10, 40, 200)).save(painted, "PNG")
    recorder = Recorder(200, answer([inline(painted.getvalue())]))
    request = EditRequest(
        "inpaint",
        SourceImage(base, "image/png", 896, 1120),
        prompt="a white marble counter by a window",
        mask=mask,
        negative_prompt="text",
        seed=3,
        output_format="png",
    )
    made = await recorder.provider().edit(MediaRoute("gemini", NANO_BANANA_PRO), request)
    assert (made.mime, made.width, made.height, made.provider_request_id) == (
        "image/png",
        896,
        1120,
        "resp-42",
    )
    with Image.open(io.BytesIO(made.content)) as out:
        rgb = out.convert("RGB")
        # The product's pixels are the photo's, the rest is the model's.
        assert rgb.getpixel((450, 550)) == (220, 20, 20)
        assert rgb.getpixel((50, 50)) == (10, 40, 200)
    sent = json.loads(recorder.requests[0].content)
    parts = sent["contents"][0]["parts"]
    assert parts[0]["inlineData"] == {
        "mimeType": "image/png",
        "data": base64.b64encode(base).decode(),
    }
    assert "a white marble counter by a window" in parts[1]["text"]
    assert parts[1]["text"].endswith("Do not include: text")
    assert sent["generationConfig"] == {
        "responseModalities": ["IMAGE"],
        "imageConfig": {"aspectRatio": "4:5", "imageSize": "1K"},
        "seed": 3,
    }


async def test_only_inpaint_on_nano_banana_pro_is_an_edit_here() -> None:
    base, mask = _staged((1024, 1024))
    recorder = Recorder(200, {})
    source = SourceImage(base, "image/png", 1024, 1024)
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await recorder.provider().edit(
            MediaRoute("gemini", NANO_BANANA_PRO), EditRequest("remove_background", source)
        )
    with pytest.raises(ProviderRejectedError, match="unsupported_model"):
        await recorder.provider().edit(
            MediaRoute("gemini", NANO_BANANA_2),
            EditRequest("inpaint", source, prompt="x", mask=mask),
        )
    wide, wide_mask = _staged((1000, 400))
    with pytest.raises(ProviderUnavailableError, match="unsupported_aspect"):
        await recorder.provider().edit(
            MediaRoute("gemini", NANO_BANANA_PRO),
            EditRequest(
                "inpaint", SourceImage(wide, "image/png", 1000, 400), prompt="x", mask=wide_mask
            ),
        )
    assert recorder.requests == []
