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
  (``media_prices.v3.yaml``).

Edits of a picture (Stability AI Image Services), docs read 2026-12-19:
- https://docs.aws.amazon.com/bedrock/latest/userguide/stable-image-services.html (thirteen
  services, each called with InvokeModel; subscribing to one enrols the account in all.
  Remove Background ``us.stability.stable-image-remove-background-v1:0``: ``image`` base64,
  ``output_format`` jpeg, png or webp, default png. Inpaint
  ``us.stability.stable-image-inpaint-v1:0``: ``prompt`` up to 10,000 characters, ``image``,
  ``mask`` (black keeps, white repaints; the image's alpha when left out), ``grow_mask`` 0
  to 20, default 5, ``negative_prompt``, ``seed`` 0 to 4294967294, ``output_format``. The
  picture: every side at least 64 pixels, at most 9,437,184 pixels, aspect ratio between
  1:2.5 and 2.5:1, JPEG, PNG or WebP. The answer is as for a generated image: ``images``,
  ``seeds``, ``finish_reasons``).
- …/model-card-stability-ai-stable-image-remove-background.html and
  …/model-card-stability-ai-stable-image-inpaint.html (lifecycle Active; Invoke only; no
  in-Region id: the US geographic profile ``us.…`` routes among us-east-1, us-east-2 and
  us-west-2).

Video from Luma Ray2 (``luma.ray-v2:0``), docs read 2026-12-18:
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-luma-ai-ray2.html
  (us-west-2 in-Region only; StartAsyncInvoke only; text and image in, video out).
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-luma.html
  (``modelInput``: ``prompt`` 1 to 5,000 characters and at most 300 tokens,
  ``aspect_ratio`` 1:1, 16:9, 9:16, 4:3, 3:4, 21:9 or 9:21, ``loop``, ``duration`` "5s" or
  "9s", ``resolution`` "540p" or "720p", ``keyframes.frame0`` an image as
  ``{"type": "image", "source": {"type": "base64", "media_type", "data"}}``, JPEG or PNG,
  512 to 4096 pixels; the MP4 is written to the S3 location in ``outputDataConfig``).
- https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/start_async_invoke.html
  (``clientRequestToken`` is the idempotency token; answer ``invocationArn``; needs
  ``bedrock:InvokeModel``) and …/get_async_invoke.html (``status`` InProgress, Completed or
  Failed, ``failureMessage``, ``outputDataConfig.s3OutputDataConfig.s3Uri``).
The output is written under ``<MOS_MEDIA_VIDEO_OUTPUT_URI>/<token>``; the file is found by
listing that prefix (the docs do not fix its name), copied into the asset store by the
caller and then deleted here.

Seed 0 asks Bedrock for a random image, so two requests with seed 0 may differ; the
gateway's request key still treats them as one request and reuses the first image.
"""

import asyncio
import base64
import binascii
import io
import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Final

import botocore.exceptions
from PIL import Image

from mos.model_gateway.media import (
    EditOperation,
    EditRequest,
    GeneratedImage,
    GeneratedVideo,
    ImageRequest,
    MediaRoute,
    VideoJobState,
    VideoRequest,
)
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient
    from mypy_boto3_s3 import S3Client

SD35_LARGE: Final = "stability.sd3-5-large-v1:0"
IMAGE_CORE: Final = "stability.stable-image-core-v1:1"
IMAGE_MODELS: Final = (SD35_LARGE, IMAGE_CORE)
# Stability AI Image Services are offered through the US geographic inference profile only
# (no in-Region model id): a call from us-west-2 may be served in us-east-1, us-east-2 or
# us-west-2.
REMOVE_BACKGROUND: Final = "us.stability.stable-image-remove-background-v1:0"
INPAINT: Final = "us.stability.stable-image-inpaint-v1:0"
EDIT_MODELS: Final[dict[EditOperation, str]] = {
    "remove_background": REMOVE_BACKGROUND,
    "inpaint": INPAINT,
}
RAY2: Final = "luma.ray-v2:0"
VIDEO_MODELS: Final = (RAY2,)
# Most objects looked at under one job's prefix.
MAX_LISTED: Final = 50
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

    def __init__(
        self,
        client: "BedrockRuntimeClient",
        *,
        s3: "S3Client | None" = None,
        video_output_uri: str | None = None,
    ) -> None:
        self._client = client
        self._s3 = s3
        self._output: tuple[str, str] | None = None
        if video_output_uri is not None:
            self._output = split_s3_uri(video_output_uri)

    # --- video (Luma Ray2) ----------------------------------------------------------------

    async def start_video(self, route: MediaRoute, request: VideoRequest, token: str) -> str:
        if route.model not in VIDEO_MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        if self._output is None:
            raise ProviderUnavailableError("not_configured", "no video output location")
        bucket, prefix = self._output
        model_input: dict[str, Any] = {
            "prompt": request.prompt,
            "aspect_ratio": request.aspect_ratio,
            "loop": request.loop,
            "duration": f"{request.seconds}s",
            "resolution": request.resolution,
        }
        if request.start_frame is not None:
            model_input["keyframes"] = {
                "frame0": {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": request.start_frame.mime,
                        "data": base64.b64encode(request.start_frame.content).decode(),
                    },
                }
            }

        def call() -> str:
            answer = self._client.start_async_invoke(
                clientRequestToken=token,
                modelId=route.model,
                modelInput=model_input,
                outputDataConfig={
                    "s3OutputDataConfig": {"s3Uri": f"s3://{bucket}/{_join(prefix, token)}"}
                },
            )
            # The job is "<invocation ARN> <token>": the token names its output prefix.
            return f"{answer['invocationArn']} {token}"

        return await _aws(call)

    async def video_state(self, route: MediaRoute, job: str) -> VideoJobState:
        def call() -> VideoJobState:
            answer = self._client.get_async_invoke(invocationArn=job.partition(" ")[0])
            status = answer["status"]
            if status == "Completed":
                return VideoJobState("succeeded")
            if status == "Failed":
                # The message can quote the prompt: keep only that it failed.
                return VideoJobState("failed", "video_failed", "the provider failed the job")
            return VideoJobState("running")

        return await _aws(call)

    def _job_prefix(self, job: str) -> tuple[str, str]:
        if self._output is None or self._s3 is None:
            raise ProviderUnavailableError("not_configured", "no video output location")
        bucket, prefix = self._output
        _, _, token = job.partition(" ")
        if not token:
            raise ProviderRejectedError("bad_job", "the job has no token")
        return bucket, _join(prefix, token) + "/"

    async def fetch_video(self, route: MediaRoute, job: str, max_bytes: int) -> GeneratedVideo:
        bucket, prefix = self._job_prefix(job)
        s3 = self._s3
        assert s3 is not None  # noqa: S101 (checked in _job_prefix)

        def call() -> GeneratedVideo:
            listed = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=MAX_LISTED)
            videos = [o for o in listed.get("Contents", []) if o["Key"].endswith(".mp4")]
            if len(videos) != 1:
                raise ProviderUnavailableError("no_output", f"{len(videos)} videos found")
            if videos[0]["Size"] > max_bytes:
                raise ProviderRejectedError("too_large", f"{videos[0]['Size']} bytes")
            body = s3.get_object(Bucket=bucket, Key=videos[0]["Key"])["Body"]
            content = body.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise ProviderRejectedError("too_large", "over the size limit")
            return GeneratedVideo(content, "video/mp4", job.partition(" ")[0].rsplit("/", 1)[-1])

        return await _aws(call)

    async def discard_video(self, route: MediaRoute, job: str) -> None:
        bucket, prefix = self._job_prefix(job)
        s3 = self._s3
        assert s3 is not None  # noqa: S101 (checked in _job_prefix)

        def call() -> None:
            listed = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=MAX_LISTED)
            for o in listed.get("Contents", []):
                s3.delete_object(Bucket=bucket, Key=o["Key"])

        await _aws(call)

    # --- images (Stability AI) ------------------------------------------------------------

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        if route.model not in IMAGE_MODELS:
            raise ProviderRejectedError("unsupported_model", route.model)
        if request.references:
            # Stability's text to image takes no reference pictures: the next route.
            raise ProviderUnavailableError("references_unsupported", route.model)
        body: dict[str, Any] = {
            "prompt": request.prompt,
            "aspect_ratio": request.aspect_ratio,
            "seed": request.seed,
            "output_format": request.output_format,
        }
        if request.negative_prompt:
            body["negative_prompt"] = request.negative_prompt
        answer, request_id = await self._invoke(route.model, body)
        return _image(answer, request_id, request.output_format)

    async def edit(self, route: MediaRoute, request: EditRequest) -> GeneratedImage:
        if EDIT_MODELS.get(request.operation) != route.model:
            raise ProviderRejectedError("unsupported_model", route.model)
        body: dict[str, Any] = {
            "image": base64.b64encode(request.image.content).decode(),
            "output_format": request.output_format,
        }
        if request.operation == "inpaint":
            body["prompt"] = request.prompt
            body["mask"] = base64.b64encode(request.mask or b"").decode()
            body["seed"] = request.seed
            if request.negative_prompt:
                body["negative_prompt"] = request.negative_prompt
        answer, request_id = await self._invoke(route.model, body)
        return _image(answer, request_id, request.output_format)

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
            return await _aws(call)
        except json.JSONDecodeError:
            raise ProviderUnavailableError("bad_answer", "the answer is not JSON") from None


def _image(answer: dict[str, Any], request_id: str, output_format: str) -> GeneratedImage:
    """The image in a Stability answer, or why there is none."""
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
    return GeneratedImage(content, MIMES[output_format], width, height, request_id)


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


async def _aws[T](call: Callable[[], T]) -> T:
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


def split_s3_uri(uri: str) -> tuple[str, str]:
    """``s3://bucket/prefix`` as (bucket, prefix without slashes at the ends)."""
    if not uri.startswith("s3://"):
        raise ValueError("the video output location is an s3:// URI")
    bucket, _, prefix = uri.removeprefix("s3://").partition("/")
    if not bucket:
        raise ValueError("the video output location names no bucket")
    return bucket, prefix.strip("/")


def _join(prefix: str, name: str) -> str:
    return f"{prefix}/{name}" if prefix else name


def _size(content: bytes) -> tuple[int, int]:
    """Width and height from the header only; the asset checks decode the whole image in
    a sandbox afterwards."""
    try:
        with Image.open(io.BytesIO(content), formats=["PNG", "JPEG"]) as probe:
            width, height = probe.size
            return int(width), int(height)
    except Exception:
        raise ProviderUnavailableError("bad_answer", "the image could not be read") from None
