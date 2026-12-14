"""Claude through the first-party Claude API, with the official ``anthropic`` SDK.

Docs read 2026-12-13: https://platform.claude.com/docs/en/api/errors (status codes, SDK error
classes, retries, request ids) and https://platform.claude.com/docs/en/about-claude/pricing.

- Thinking cannot be turned off on Claude Opus 5.5; ``output_config.effort`` sets its depth
  (the model's default is medium, so the route always sends one).
- No sampling parameters (``temperature``/``top_p``/``top_k``): API version 2026-10-21 rejects
  them, and the SDK sends that version.
- Top-level ``cache_control`` turns on automatic prompt caching (5-minute writes).
- Structured output: ``output_config.format`` with a JSON schema (docs read 2026-12-13:
  https://platform.claude.com/docs/en/build-with-claude/structured-outputs).
- The SDK retries 408/409/429/5xx and connection errors ``max_retries`` times; what reaches
  this module is a failure the SDK gave up on.
"""

import anthropic
from anthropic.types import (
    AssistantMessageParam,
    CacheControlEphemeralParam,
    JSONOutputFormatParam,
    OutputConfigParam,
    UserMessageParam,
)

from mos.model_gateway.types import (
    Completion,
    ModelRequest,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
    Usage,
)

# Statuses where another route may succeed: billing (402), timeouts (408), conflicts
# (409), rate limits (429) and every server-side failure.
_UNAVAILABLE_STATUSES = frozenset({402, 408, 409, 429})


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, client: anthropic.AsyncAnthropic) -> None:
        self._client = client

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        messages: list[UserMessageParam | AssistantMessageParam] = [
            UserMessageParam(role="user", content=m.text)
            if m.role == "user"
            else AssistantMessageParam(role="assistant", content=m.text)
            for m in request.messages
        ]
        try:
            message = await self._client.messages.create(
                model=route.model,
                max_tokens=request.max_tokens or route.max_tokens,
                system=request.system,
                messages=messages,
                output_config=_output_config(route, request),
                cache_control=CacheControlEphemeralParam(type="ephemeral"),
            )
        except anthropic.RateLimitError as exc:
            raise ProviderUnavailableError("rate_limited", _detail(exc)) from None
        except anthropic.OverloadedError as exc:
            raise ProviderUnavailableError("overloaded", _detail(exc)) from None
        except anthropic.InternalServerError as exc:
            raise ProviderUnavailableError("server_error", _detail(exc)) from None
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise ProviderUnavailableError("credentials", _detail(exc)) from None
        except anthropic.NotFoundError as exc:
            raise ProviderUnavailableError("model_not_found", _detail(exc)) from None
        except anthropic.APIStatusError as exc:
            if exc.status_code in _UNAVAILABLE_STATUSES:
                raise ProviderUnavailableError(f"status_{exc.status_code}", _detail(exc)) from None
            raise ProviderRejectedError(f"status_{exc.status_code}", _detail(exc)) from None
        except anthropic.APITimeoutError:
            raise ProviderUnavailableError("timeout") from None
        except anthropic.APIConnectionError:
            raise ProviderUnavailableError("connection") from None

        usage = message.usage
        writes = usage.cache_creation
        write_1h = writes.ephemeral_1h_input_tokens if writes is not None else 0
        write_total = usage.cache_creation_input_tokens or 0
        refusal = None
        if message.stop_reason == "refusal" and message.stop_details is not None:
            refusal = message.stop_details.category
        return Completion(
            text="".join(block.text for block in message.content if block.type == "text"),
            stop_reason=message.stop_reason or "unknown",
            usage=Usage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_write_5m_tokens=write_total - write_1h,
                cache_write_1h_tokens=write_1h,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
            ),
            model=message.model,
            provider_request_id=message._request_id,
            refusal_category=refusal,
        )


def _output_config(route: Route, request: ModelRequest) -> OutputConfigParam:
    config = OutputConfigParam(effort=route.effort)
    if request.output_schema is not None:
        # Constrained decoding to the schema. The SDK's transform drops keywords the API
        # does not enforce (lengths, bounds) into descriptions; the gateway still validates
        # the answer against the full schema.
        config["format"] = JSONOutputFormatParam(
            type="json_schema", schema=anthropic.transform_schema(request.output_schema)
        )
    return config


def _detail(exc: anthropic.APIStatusError) -> str:
    # Never the prompt: only the status, the provider's error type and its request id.
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error") if isinstance(body.get("error"), dict) else {}
    kind = error.get("type", "") if isinstance(error, dict) else ""
    return f"{exc.status_code} {kind} request_id={exc.request_id}".strip()[:300]
