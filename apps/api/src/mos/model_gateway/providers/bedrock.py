"""Claude on Amazon Bedrock, the backup route when the Claude API is unavailable (OD-08,
decided 2026-12-14: Claude API first, Bedrock as backup). The official ``anthropic`` SDK's
Bedrock client sends the same Messages API request to the ``bedrock-runtime`` endpoint's
InvokeModel API, signed with the task's AWS credentials (SigV4), so this provider is the
Claude API provider with Bedrock's differences.

Docs read 2026-12-14:
- https://platform.claude.com/docs/en/build-with-claude/claude-on-amazon-bedrock-legacy
  (``AnthropicBedrock``; model ids are inference profiles such as
  ``global.anthropic.claude-opus-5-5``; global endpoints carry no price premium, regional
  ones 10%; automatic prompt caching, the top-level ``cache_control``, is not supported, so
  the system prompt carries an explicit breakpoint; structured outputs, tool use and
  thinking are supported).
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.html
  (from ap-south-1, Mumbai, Claude Opus 5.5 is offered only through the global inference
  profile: no in-region or geographic profile, so requests may be served from other AWS
  regions).
- https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModel.html
  (errors: ThrottlingException and ModelNotReadyException 429, ModelTimeoutException 408,
  ModelErrorException 424, ServiceUnavailableException 503, InternalServerException 500,
  AccessDeniedException 403, ResourceNotFoundException 404, ValidationException 400,
  ServiceQuotaExceededException 400 "You can resubmit your request later").
"""

import anthropic

from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.types import (
    Completion,
    ModelRequest,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
)


class BedrockProvider(AnthropicProvider):
    name = "bedrock"
    automatic_caching = False

    def __init__(self, client: anthropic.AsyncAnthropicBedrock) -> None:
        super().__init__(client)

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        try:
            return await super().complete(route, request)
        except RuntimeError as exc:
            # The SDK raises this when the AWS credential chain finds nothing to sign with.
            if "AWS credentials" in str(exc):
                raise ProviderUnavailableError("credentials", "no AWS credentials") from None
            raise

    def _status_error(
        self, exc: anthropic.APIStatusError
    ) -> ProviderUnavailableError | ProviderRejectedError:
        kind = _error_type(exc)
        if kind == "ServiceQuotaExceededException":
            return ProviderUnavailableError("quota", self._detail(exc))
        if exc.status_code == 424:  # ModelErrorException: the model failed, not the request
            return ProviderUnavailableError("model_error", self._detail(exc))
        return super()._status_error(exc)

    def _detail(self, exc: anthropic.APIStatusError) -> str:
        # Never the prompt (Bedrock's message can quote input): the status, AWS's error type
        # and its request id.
        request_id = exc.response.headers.get("x-amzn-requestid", "")
        return f"{exc.status_code} {_error_type(exc)} request_id={request_id}".strip()[:300]


def _error_type(exc: anthropic.APIStatusError) -> str:
    # "ThrottlingException:http://internal.amazon.com/coral/..." -> "ThrottlingException"
    return exc.response.headers.get("x-amzn-errortype", "").split(":", 1)[0][:80]
