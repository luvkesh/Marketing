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
- Tool use (docs read 2026-12-13:
  https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview and
  .../tool-use/parallel-tool-use): tools go in ``tools`` with ``tool_choice`` left at auto
  (forcing a call is a 400 on Claude Opus 5.5). A turn that calls tools ends with
  ``stop_reason`` "tool_use" and ``tool_use`` blocks. The whole assistant turn, thinking
  blocks included, is sent back unchanged, then one user message with a ``tool_result`` per
  call, before any text.
"""

from typing import Any, cast

import anthropic
from anthropic.types import (
    AssistantMessageParam,
    CacheControlEphemeralParam,
    ContentBlockParam,
    JSONOutputFormatParam,
    MessageParam,
    OutputConfigParam,
    TextBlockParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlockParam,
    UserMessageParam,
)

from mos.model_gateway.types import (
    Completion,
    Message,
    ModelRequest,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
    ToolCall,
    Usage,
)

# Statuses where another route may succeed: billing (402), timeouts (408), conflicts
# (409), rate limits (429) and every server-side failure.
_UNAVAILABLE_STATUSES = frozenset({402, 408, 409, 429})


class AnthropicProvider:
    name = "anthropic"
    # Top-level ``cache_control`` (automatic prompt caching). Where a platform lacks it, the
    # system prompt carries an explicit breakpoint instead.
    automatic_caching = True

    def __init__(self, client: anthropic.AsyncAnthropic | anthropic.AsyncAnthropicBedrock) -> None:
        self._client = client

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        messages = [self._message(m) for m in request.messages]
        tools = [
            ToolParam(name=t.name, description=t.description, input_schema=t.input_schema)
            for t in request.tools
        ]
        cache = CacheControlEphemeralParam(type="ephemeral")
        system: str | list[TextBlockParam] | anthropic.Omit = request.system
        if not self.automatic_caching:
            system = (
                [TextBlockParam(type="text", text=request.system, cache_control=cache)]
                if request.system
                else anthropic.omit
            )
        try:
            message = await self._client.messages.create(
                model=route.model,
                max_tokens=request.max_tokens or route.max_tokens,
                system=system,
                messages=messages,
                output_config=_output_config(route, request),
                cache_control=cache if self.automatic_caching else anthropic.omit,
                tools=tools if tools else anthropic.omit,
            )
        except anthropic.APIStatusError as exc:
            raise self._status_error(exc) from None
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
        calls = tuple(
            ToolCall(block.id, block.name, dict(block.input))
            for block in message.content
            if block.type == "tool_use"
        )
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
            tool_calls=calls,
            provider_content=(
                tuple(block.to_dict(mode="json") for block in message.content) if calls else None
            ),
        )

    def _message(self, m: Message) -> MessageParam:
        if m.role == "user":
            if not m.tool_results:
                return UserMessageParam(role="user", content=m.text)
            # Every result in one message, before any text (parallel tool use rules).
            blocks: list[ContentBlockParam] = [
                ToolResultBlockParam(
                    type="tool_result",
                    tool_use_id=r.call_id,
                    content=r.content,
                    is_error=r.is_error,
                )
                for r in m.tool_results
            ]
            if m.text:
                blocks.append(TextBlockParam(type="text", text=m.text))
            return UserMessageParam(role="user", content=blocks)
        if m.provider_content is not None and m.provider == self.name:
            # Exactly as the API returned it, thinking blocks and signatures included.
            replay = cast(Any, list(m.provider_content))
            return AssistantMessageParam(role="assistant", content=replay)
        if m.tool_calls:
            parts: list[ContentBlockParam] = (
                [TextBlockParam(type="text", text=m.text)] if m.text else []
            )
            parts += [
                ToolUseBlockParam(type="tool_use", id=c.id, name=c.name, input=c.arguments)
                for c in m.tool_calls
            ]
            return AssistantMessageParam(role="assistant", content=parts)
        return AssistantMessageParam(role="assistant", content=m.text)

    def _status_error(
        self, exc: anthropic.APIStatusError
    ) -> ProviderUnavailableError | ProviderRejectedError:
        detail = self._detail(exc)
        if isinstance(exc, anthropic.RateLimitError):
            return ProviderUnavailableError("rate_limited", detail)
        if isinstance(exc, anthropic.OverloadedError):
            return ProviderUnavailableError("overloaded", detail)
        if isinstance(exc, anthropic.InternalServerError):
            return ProviderUnavailableError("server_error", detail)
        if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            return ProviderUnavailableError("credentials", detail)
        if isinstance(exc, anthropic.NotFoundError):
            return ProviderUnavailableError("model_not_found", detail)
        if exc.status_code in _UNAVAILABLE_STATUSES:
            return ProviderUnavailableError(f"status_{exc.status_code}", detail)
        return ProviderRejectedError(f"status_{exc.status_code}", detail)

    def _detail(self, exc: anthropic.APIStatusError) -> str:
        # Never the prompt: only the status, the provider's error type and its request id.
        body = exc.body if isinstance(exc.body, dict) else {}
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        kind = error.get("type", "") if isinstance(error, dict) else ""
        return f"{exc.status_code} {kind} request_id={exc.request_id}".strip()[:300]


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
