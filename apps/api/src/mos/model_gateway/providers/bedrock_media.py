"""Images from Stability AI models on Amazon Bedrock (OD-16, decided by the owner
2026-12-18: Stability AI for images, Luma Ray2 for video, both on Bedrock).

The provider calls ``bedrock-runtime`` InvokeModel in us-west-2 (Oregon), the only region
these models are offered in, signed with the process's AWS credentials (the ECS task role).
boto3 is synchronous, so each call runs in a worker thread. Prompts therefore leave India
for the United States; the owner accepted this with the choice.

Docs read 2026-12-18:
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-diffusion-3-5-large.html
  (``stability.sd3-5-large-v1:0``: us-west-2 in-region only, no geo or global profile,
  InvokeModel only, lifecycle Active).
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-core-1-0.html
  (``stability.stable-image-core-v1:1``: the same, Active). Stable Image Ultra
  (``stability.stable-image-ultra-v1:1``) is Legacy with end of life 2027-05-09, so it is
  not routed.
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-diffusion-3-5-large.html
  and …/model-parameters-diffusion-stable-ultra-text-image-request-response.html (request:
  ``prompt`` up to 10,000 characters, ``aspect_ratio`` one of 16:9, 1:1, 21:9, 2:3, 3:2,
  4:5, 5:4, 9:16, 9:21, ``seed`` 0 to 4294967294 where 0 means random, ``negative_prompt``,
  ``output_format`` jpeg, png or webp; response: ``images`` as base64, ``seeds``,
  ``finish_reasons`` with null for success, ``"Filter reason: prompt"``, ``"Filter reason:
  output image"``, ``"Filter reason: input image"`` or ``"Inference error"``).
- https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModel.html
  (errors: ThrottlingException and ModelNotReadyException 429, ModelTimeoutException 408,
  ModelErrorException 424, ServiceUnavailableException 503, InternalServerException 500,
  AccessDeniedException 403, ResourceNotFoundException 404, ValidationException 400,
  ServiceQuotaExceededException 400).
- Prices: AWS Price List API, offer AmazonBedrockFoundationModels, us-west-2
  (``media_prices.v2.yaml``).

Seed 0 asks Bedrock for a random image, so two requests with seed 0 may differ; the
gateway's request key still treats them as one request and reuses the first image.
"""

import asyncio
import base64
import binascii
import io
import json
from typing import TYPE_CHECKING, Any, Final

import botocore.exceptions
from PIL import Image

from mos.model_gateway.media import GeneratedImage, ImageRequest, MediaRoute
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

SD35_LARGE: Final = "stability.sd3-5-large-v1:0"
IMAGE_CORE: Final = "stability.stable-image-core-v1:1"
IMAGE_MODELS: Final = (SD35_LARGE, IMAGE_CORE)
MEDIA_REGION: Final = "us-west-2"
MIMES: Final = {"png": "image/png", "jpeg": "image/jpeg"}
# The models' own errors that another try, or another model, may get past.
UNAVAILABLE: Final = {
    "ThrottlingException": "rate_limited",
    "ModelNotReadyException": "not_ready",
    "ModelTimeoutException": "timeout",
    "ModelErrorException": "model_error",
    "ServiceUnavailableException": "overloaded",
    "InternalServerException": "server_error",
    "ServiceQuotaExceededException": "quota",
    # Model access not granted, or the Marketplace offer not accepted, for this model.
    "AccessDeniedException": "access_denied",
    "ResourceNotFoundException": "model_not_found",
}
TERMS: Final = (
    "Made with a Stability AI model on Amazon Bedrock under the AWS Service Terms and the "
    "model's AWS Marketplace offer accepted for the account."
)


class BedrockMediaProvider:
    name = "bedrock"
    terms = TERMS

    def __init__(self, client: "BedrockRuntimeClient") -> None:
        self._client = client

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        if route.model not in IMAGE_MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        body: dict[str, Any] = {
            "prompt": request.prompt,
            "aspect_ratio": request.aspect_ratio,
            "seed": request.seed,
            "output_format": request.output_format,
        }
        if request.negative_prompt:
            body["negative_prompt"] = request.negative_prompt
        answer, request_id = await self._invoke(route.model, body)
        reasons = answer.get("finish_reasons") or [None]
        reason = reasons[0]
        if reason is not None:
            text = str(reason)[:120]
            if text.startswith("Filter reason"):
                raise ProviderRejectedError("content_filtered", f"{text} request_id={request_id}")
            raise ProviderUnavailableError("model_error", f"{text} request_id={request_id}")
        images = answer.get("images") or []
        if not images or not isinstance(images[0], str):
            raise ProviderUnavailableError("empty_answer", f"no image request_id={request_id}")
        try:
            content = base64.b64decode(images[0], validate=True)
        except (binascii.Error, ValueError):
            raise ProviderUnavailableError("bad_answer", f"request_id={request_id}") from None
        width, height = _size(content)
        return GeneratedImage(content, MIMES[request.output_format], width, height, request_id)

    async def _invoke(self, model: str, body: dict[str, Any]) -> tuple[dict[str, Any], str]:
        def call() -> tuple[dict[str, Any], str]:
            response = self._client.invoke_model(
                modelId=model,
                body=json.dumps(body),
                contentType="application/json",
                accept="application/json",
            )
            request_id = response.get("ResponseMetadata", {}).get("RequestId", "")
            return json.loads(response["body"].read()), request_id

        try:
            return await asyncio.to_thread(call)
        except botocore.exceptions.ClientError as exc:
            raise client_error(exc) from None
        except botocore.exceptions.NoCredentialsError:
            raise ProviderUnavailableError("credentials", "no AWS credentials") from None
        except (
            botocore.exceptions.ConnectionError,
            botocore.exceptions.ReadTimeoutError,
            botocore.exceptions.ConnectTimeoutError,
        ) as exc:
            raise ProviderUnavailableError("network", type(exc).__name__) from None
        except json.JSONDecodeError:
            raise ProviderUnavailableError("bad_answer", "the answer is not JSON") from None


def client_error(
    exc: botocore.exceptions.ClientError,
) -> ProviderUnavailableError | ProviderRejectedError:
    """AWS's error as the gateway's: never the message, which can quote the prompt."""
    error = exc.response.get("Error", {})
    code = str(error.get("Code", ""))[:80]
    meta = exc.response.get("ResponseMetadata", {})
    detail = f"{meta.get('HTTPStatusCode', '')} {code} request_id={meta.get('RequestId', '')}"
    if code in UNAVAILABLE:
        return ProviderUnavailableError(UNAVAILABLE[code], detail.strip()[:300])
    # ValidationException and anything unknown: the request itself was refused.
    kind = "invalid_request" if code == "ValidationException" else "refused"
    return ProviderRejectedError(kind, detail.strip()[:300])


def _size(content: bytes) -> tuple[int, int]:
    """Width and height from the header only; the asset checks decode the whole image in
    a sandbox afterwards."""
    try:
        with Image.open(io.BytesIO(content), formats=["PNG", "JPEG"]) as probe:
            width, height = probe.size
            return int(width), int(height)
    except Exception:
        raise ProviderUnavailableError("bad_answer", "the image could not be read") from None
