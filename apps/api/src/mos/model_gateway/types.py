"""The gateway's provider-neutral request, response and error types."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]


@dataclass(frozen=True)
class Message:
    role: Role
    text: str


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
