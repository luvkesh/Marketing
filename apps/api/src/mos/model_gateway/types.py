"""The gateway's provider-neutral request, response and error types."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call. The caller runs it; the gateway never does."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class Message:
    role: Role
    text: str = ""
    # Assistant turns that called tools: the calls, and the provider's own content blocks,
    # replayed unchanged to that provider (thinking blocks must go back as they came).
    tool_calls: tuple[ToolCall, ...] = ()
    provider: str | None = None
    provider_content: tuple[dict[str, Any], ...] | None = None
    # User turns answering tool calls: one result per call, all in one message.
    tool_results: tuple[ToolResult, ...] = ()


@dataclass(frozen=True)
class ModelRequest:
    task_type: str
    system: str
    messages: tuple[Message, ...]
    # None means the route's default.
    max_tokens: int | None = None
    # JSON Schema the answer must match (structured output). The gateway validates every
    # answer itself; providers that can constrain decoding to the schema do so.
    output_schema: dict[str, Any] | None = None
    # Tools the model may call instead of answering. A turn that calls tools is not
    # validated against ``output_schema``: only the final answer is.
    tools: tuple[ToolSpec, ...] = ()


@dataclass(frozen=True)
class Attribution:
    """What a model call's cost is attributed to (backlog 2.7.1). The caller knows; the
    gateway writes it on every ledger row of the call."""

    department: str | None = None
    agent_ref: str | None = None
    task_id: UUID | None = None
    workflow_instance_id: UUID | None = None
    workflow_key: str | None = None


NO_ATTRIBUTION = Attribution()


@dataclass(frozen=True)
class Route:
    provider: str
    model: str
    effort: Effort = "medium"
    max_tokens: int = 16_000


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    # Prompt-cache writes by lifetime, and cache reads. Each is priced separately.
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        """Every input token of the request, cached or not (Haiku 5.5's price tier)."""
        return (
            self.input_tokens
            + self.cache_write_5m_tokens
            + self.cache_write_1h_tokens
            + self.cache_read_tokens
        )


@dataclass(frozen=True)
class Completion:
    text: str
    # end_turn, max_tokens, refusal, ...: the provider's own stop reason.
    stop_reason: str
    usage: Usage
    model: str
    provider_request_id: str | None = None
    # Set when the model declined (stop_reason "refusal"), e.g. a safety category.
    refusal_category: str | None = None
    # Tools the model asked to call (stop_reason "tool_use"), and the provider's content
    # blocks for replaying the turn (see ``Message.provider_content``).
    tool_calls: tuple[ToolCall, ...] = ()
    provider_content: tuple[dict[str, Any], ...] | None = None

    def as_message(self, provider: str) -> Message:
        """This answer as the assistant turn of the next request."""
        return Message("assistant", self.text, self.tool_calls, provider, self.provider_content)


class ProviderUnavailableError(Exception):
    """The provider could not answer (outage, overload, rate limit, timeout, credentials,
    model not offered). The gateway tries the next route."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


class ProviderRejectedError(Exception):
    """The provider refused the request itself (invalid, too large). Another provider
    would refuse it too, so the gateway stops."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


class Provider(Protocol):
    name: str

    async def complete(self, route: Route, request: ModelRequest) -> Completion: ...
