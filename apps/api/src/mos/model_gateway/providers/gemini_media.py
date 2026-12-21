"""Pictures from Google's Gemini image models ("Nano Banana") through the Gemini API.

The owner asked on 2026-12-20 for media made with top-end models (Higgsfield, Nano Banana,
Tripo and the like). Nano Banana Pro (``gemini-3-pro-image``) is routed first, Nano
Banana 2 (``gemini-3.1-flash-image``) when it is unavailable, and the Stability AI models
on Bedrock (OD-16) after both. The provider is on only when ``MOS_MEDIA_GEMINI_API_KEY``
is set. The key must belong to a Google Cloud project with billing on (the paid tier):
on the free tier Google uses prompts and answers to improve its products; on the paid
tier it does not.

Docs read 2026-12-20:
- https://ai.google.dev/gemini-api/docs/image-generation (now served from
  aistudio.google.com/docs/image-generation): model codes ``gemini-3-pro-image`` (Nano
  Banana Pro), ``gemini-3.1-flash-image`` (Nano Banana 2), ``gemini-3.1-flash-lite-image``,
  ``gemini-nano-banana-2.1`` and the legacy ``gemini-2.5-flash-image`` (shut down
  2027-03-15). Gemini 3 image models think before drawing; thinking cannot be turned off
  and thought parts can hold interim images, which are not the answer. Every generated
  image carries a SynthID watermark.
- https://ai.google.dev/api/generate-content and the API's discovery document
  (https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta, revision
  20261219): ``POST /v1beta/models/{model}:generateContent`` with the key in the
  ``x-goog-api-key`` header; ``generationConfig.responseModalities`` ["IMAGE"],
  ``generationConfig.imageConfig.aspectRatio`` one of 1:1, 1:4, 4:1, 1:8, 8:1, 2:3, 3:2,
  3:4, 4:3, 4:5, 5:4, 9:16, 16:9, 21:9 and ``imageSize`` 512, 1K, 2K or 4K (default 1K);
  ``generationConfig.seed``. The answer: ``candidates[].content.parts[]`` with
  ``inlineData`` {``mimeType``, ``data`` base64} and ``thought``; ``finishReason`` (STOP,
  SAFETY, PROHIBITED_CONTENT, BLOCKLIST, SPII, IMAGE_SAFETY, IMAGE_PROHIBITED_CONTENT,
  IMAGE_RECITATION, IMAGE_OTHER, NO_IMAGE, OTHER, ...); ``promptFeedback.blockReason``;
  ``responseId``. There is no output format setting, so a picture that comes back in the
  other format is converted here.
- Prices (https://ai.google.dev/gemini-api/docs/pricing, paid tier): Nano Banana Pro about
  $0.134 a 1K or 2K picture ($120 per million image tokens), Nano Banana 2 about $0.067 a
  1K picture ($60 per million). The prompt's input tokens and the thinking tokens are
  billed on top (usually under a cent a picture) and are not in the price
  table: a known undercount, written in ``media_prices.v4.yaml``.
- Terms: https://ai.google.dev/gemini-api/terms (Gemini API Additional Terms of Service)
  and the Generative AI Prohibited Use Policy.

Prompts leave India for Google's servers. Errors never carry Google's message, which can
quote the prompt.
"""

import asyncio
import base64
import binascii
import io
from collections.abc import Callable
from typing import Any, Final

import httpx
from PIL import Image

from mos.model_gateway.media import (
    EditRequest,
    GeneratedImage,
    ImageRequest,
    MediaRoute,
    Reference,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

BASE_URL: Final = "https://generativelanguage.googleapis.com/v1beta"
NANO_BANANA_PRO: Final = "gemini-3-pro-image"
NANO_BANANA_2: Final = "gemini-3.1-flash-image"
IMAGE_MODELS: Final = (NANO_BANANA_PRO, NANO_BANANA_2)
# Repainting around a kept part of a picture ("inpaint"): Nano Banana Pro, in front of
# Stability's Inpaint. Gemini takes no mask, so the model is shown the picture and asked to
# change only the background, and the part the mask keeps (black) is then put back from the
# picture sent, pixel for pixel: what the mask keeps is never the model's.
EDIT_MODELS: Final = {"inpaint": NANO_BANANA_PRO}
_RESTAGE: Final = (
    "Edit this photo. Keep the product in the middle exactly as it is: same shape, colours, "
    "label, size and place. Replace only the plain grey background around it with this "
    "scene: {scene}. Match the light on the product and give it a soft natural shadow where "
    "it stands."
)
# What imageConfig.aspectRatio takes. The gateway's 9:21 is not among them: such a picture
# is left to the next route.
ASPECT_RATIOS: Final = frozenset(
    {"1:1", "1:4", "4:1", "1:8", "8:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16",
     "16:9", "21:9"}
)  # fmt: skip
# Pictures of people a model keeps the look of (Gemini image generation docs, 2026-12-21).
MAX_CHARACTERS: Final = {NANO_BANANA_PRO: 5, NANO_BANANA_2: 4}


def _references_note(references: tuple[Reference, ...]) -> str:
    """Tells the model what each picture sent before the prompt is for."""
    lines = []
    for i, r in enumerate(references, start=1):
        if r.role == "character":
            lines.append(
                f"Picture {i} shows the person to show: keep their face, skin tone, hair and "
                "build exactly; change only pose, clothes and setting as the prompt asks."
            )
        else:
            lines.append(
                f"Picture {i} shows a thing to place in the scene exactly as it is (shape, "
                "colours, any text or logo unchanged), lit and placed naturally, as a real part "
                "of the scene, never pasted on top."
            )
    return "\n".join(lines)


# The size the price table prices.
IMAGE_SIZE: Final = "1K"
# A 4K picture is 4096 pixels on its long side; anything far bigger is not an answer.
MAX_PIXELS: Final = 4096 * 4096 * 2
MAX_ANSWER_BYTES: Final = 64 * 1024 * 1024
TIMEOUT: Final = httpx.Timeout(120.0, connect=10.0)
MIMES: Final = {"png": "image/png", "jpeg": "image/jpeg"}
PIL_FORMATS: Final = {"image/png": "PNG", "image/jpeg": "JPEG"}
# Answers that say the request or the picture broke Google's content rules.
FILTERED: Final = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY",
     "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION", "RECITATION"}
)  # fmt: skip
# HTTP statuses another try, or another model, may get past.
UNAVAILABLE: Final = {
    401: "access_denied",
    403: "access_denied",
    404: "model_not_found",
    408: "timeout",
    429: "rate_limited",
    500: "server_error",
    502: "server_error",
    503: "overloaded",
    504: "timeout",
}
TERMS: Final = (
    "Made with a Google Gemini image model (Nano Banana) through the Gemini API under the "
    "Gemini API Additional Terms of Service; carries Google's SynthID watermark."
)

ClientFactory = Callable[[], httpx.AsyncClient]


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)


class GeminiMediaProvider:
    name = "gemini"
    terms = TERMS

    def __init__(self, api_key: str, *, client: ClientFactory = _default_client) -> None:
        if not api_key:
            raise ValueError("the Gemini API needs a key")
        self._key = api_key
        self._client = client

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        if route.model not in IMAGE_MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        if request.aspect_ratio not in ASPECT_RATIOS:
            raise ProviderUnavailableError("unsupported_aspect", request.aspect_ratio)
        prompt = request.prompt
        if request.negative_prompt:
            # The API has no negative prompt; the model reads it as an instruction.
            prompt = f"{prompt}\n\nDo not include: {request.negative_prompt}"
        config: dict[str, Any] = {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": request.aspect_ratio, "imageSize": IMAGE_SIZE},
        }
        if request.seed:
            config["seed"] = request.seed
        characters = sum(1 for r in request.references if r.role == "character")
        if characters > MAX_CHARACTERS[route.model]:
            raise ProviderUnavailableError("too_many_people", f"{characters} pictures of people")
        parts: list[dict[str, Any]] = [
            {"inlineData": {"mimeType": r.mime, "data": base64.b64encode(r.content).decode()}}
            for r in request.references
        ]
        if request.references:
            prompt = f"{_references_note(request.references)}\n\n{prompt}"
        parts.append({"text": prompt})
        body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
        answer = await self._post(route.model, body)
        return await _image(answer, request.output_format)

    async def edit(self, route: MediaRoute, request: EditRequest) -> GeneratedImage:
        if request.operation != "inpaint" or EDIT_MODELS.get("inpaint") != route.model:
            raise ProviderRejectedError("unsupported_model", route.model)
        if request.prompt is None or request.mask is None:
            raise ProviderRejectedError("invalid_request", "inpainting needs a prompt and a mask")
        source = request.image
        ratio = _nearest_ratio(source.width, source.height)
        if ratio is None:
            raise ProviderUnavailableError("unsupported_aspect", f"{source.width}x{source.height}")
        text = _RESTAGE.format(scene=request.prompt)
        if request.negative_prompt:
            text = f"{text}\n\nDo not include: {request.negative_prompt}"
        config: dict[str, Any] = {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": ratio, "imageSize": IMAGE_SIZE},
        }
        if request.seed:
            config["seed"] = request.seed
        picture = {"mimeType": source.mime, "data": base64.b64encode(source.content).decode()}
        body = {
            "contents": [{"role": "user", "parts": [{"inlineData": picture}, {"text": text}]}],
            "generationConfig": config,
        }
        answer = await self._post(route.model, body)
        made = await _image(answer, "png")
        content, width, height = await asyncio.to_thread(
            _keep_masked, made.content, source.content, request.mask, source.width,
            source.height, request.output_format,
        )  # fmt: skip
        return GeneratedImage(
            content, MIMES[request.output_format], width, height, made.provider_request_id
        )

    async def _post(self, model: str, body: dict[str, Any]) -> dict[str, Any]:
        url = f"{BASE_URL}/models/{model}:generateContent"
        try:
            async with self._client() as client:
                response = await client.post(url, json=body, headers={"x-goog-api-key": self._key})
        except httpx.TimeoutException:
            raise ProviderUnavailableError("timeout", "no answer in time") from None
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        status = response.status_code
        if status != 200:
            detail = f"{status}"
            if status in UNAVAILABLE:
                raise ProviderUnavailableError(UNAVAILABLE[status], detail)
            kind = "invalid_request" if status == 400 else "refused"
            raise ProviderRejectedError(kind, detail)
        if len(response.content) > MAX_ANSWER_BYTES:
            raise ProviderUnavailableError("bad_answer", "the answer is too large")
        try:
            data = response.json()
        except ValueError:
            raise ProviderUnavailableError("bad_answer", "the answer is not JSON") from None
        if not isinstance(data, dict):
            raise ProviderUnavailableError("bad_answer", "the answer is not an object")
        return data


async def _image(answer: dict[str, Any], output_format: str) -> GeneratedImage:
    """The picture in a generateContent answer, or why there is none."""
    request_id = str(answer.get("responseId") or "")[:120] or None
    tail = f" request_id={request_id}" if request_id else ""
    blocked = (answer.get("promptFeedback") or {}).get("blockReason")
    if blocked:
        raise ProviderRejectedError("content_filtered", f"prompt {str(blocked)[:40]}{tail}")
    candidates = answer.get("candidates") or []
    if not candidates or not isinstance(candidates[0], dict):
        raise ProviderUnavailableError("empty_answer", f"no candidate{tail}")
    candidate = candidates[0]
    reason = str(candidate.get("finishReason") or "")[:40]
    if reason in FILTERED:
        raise ProviderRejectedError("content_filtered", f"{reason}{tail}")
    parts = (candidate.get("content") or {}).get("parts") or []
    # The last picture that is not a thought is the answer.
    found: dict[str, Any] | None = None
    for part in parts:
        if isinstance(part, dict) and not part.get("thought") and part.get("inlineData"):
            found = part["inlineData"]
    if found is None:
        raise ProviderUnavailableError("empty_answer", f"no image {reason or 'STOP'}{tail}")
    mime = str(found.get("mimeType") or "")
    if mime not in PIL_FORMATS:
        raise ProviderUnavailableError("bad_answer", f"unexpected {mime[:40]}{tail}")
    try:
        content = base64.b64decode(str(found.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise ProviderUnavailableError("bad_answer", f"bad base64{tail}") from None
    wanted = MIMES[output_format]
    content, width, height = await asyncio.to_thread(_as_format, content, mime, wanted)
    return GeneratedImage(content, wanted, width, height, request_id)


def _as_format(content: bytes, mime: str, wanted: str) -> tuple[bytes, int, int]:
    """The picture in the format asked for, with its size. The size is read from the
    header first, so a picture far too big is refused before it is decoded."""
    try:
        with Image.open(io.BytesIO(content), formats=[PIL_FORMATS[mime]]) as probe:
            width, height = (int(v) for v in probe.size)
            if width * height > MAX_PIXELS:
                raise ProviderUnavailableError("bad_answer", "the image is too large")
            if mime == wanted:
                return content, width, height
            picture = probe.convert("RGB") if wanted == "image/jpeg" else probe.convert("RGBA")
    except ProviderUnavailableError:
        raise
    except Exception:
        raise ProviderUnavailableError("bad_answer", "the image could not be read") from None
    out = io.BytesIO()
    if wanted == "image/jpeg":
        picture.save(out, "JPEG", quality=92)
    else:
        picture.save(out, "PNG")
    return out.getvalue(), width, height


def _nearest_ratio(width: int, height: int) -> str | None:
    """The supported ratio closest to the picture's, if one is within 3 percent."""
    best: tuple[float, str] | None = None
    for ratio in ASPECT_RATIOS:
        w, h = (int(v) for v in ratio.split(":"))
        off = abs((width / height) / (w / h) - 1)
        if best is None or off < best[0]:
            best = (off, ratio)
    return best[1] if best is not None and best[0] <= 0.03 else None


def _keep_masked(
    painted: bytes, source: bytes, mask: bytes, width: int, height: int, output_format: str
) -> tuple[bytes, int, int]:
    """The painted picture at the source's size with the source's pixels put back where the
    mask is black. The source and mask are ours; the painted picture's size was checked."""
    try:
        with (
            Image.open(io.BytesIO(painted), formats=["PNG"]) as drawn,
            Image.open(io.BytesIO(source), formats=["PNG", "JPEG", "WEBP"]) as kept,
            Image.open(io.BytesIO(mask), formats=["PNG"]) as marks,
        ):
            out = drawn.convert("RGB")
            if out.size != (width, height):
                out = out.resize((width, height), Image.Resampling.LANCZOS)
            keep = marks.convert("L")
            if keep.size != (width, height):
                raise ProviderRejectedError("invalid_request", "the mask is not the picture's size")
            # Black (kept) becomes 255 in the paste mask.
            out.paste(kept.convert("RGB"), (0, 0), keep.point(lambda v: 255 if v < 128 else 0))
    except ProviderRejectedError:
        raise
    except Exception:
        raise ProviderUnavailableError("bad_answer", "the image could not be read") from None
    buffer = io.BytesIO()
    if output_format == "jpeg":
        out.save(buffer, "JPEG", quality=92)
    else:
        out.save(buffer, "PNG")
    return buffer.getvalue(), width, height
