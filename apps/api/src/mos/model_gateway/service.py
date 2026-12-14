"""``Gateway.generate``: try each route of the task type in order, record every attempt in
``model_usage`` with its exact cost, and move on only when a provider is unavailable.

Refusals and invalid requests end the call: a refusal is the model's answer (the caller
escalates it to a person), and a request one provider rejects as invalid is not retried on
another. Nothing here raises after writing: the caller commits the session, so failed
attempts are kept in the ledger, then reports the outcome.

With a ``ledger`` sessionmaker (every process sets one), each attempt's ``model_usage`` row
is committed in its own transaction as soon as the provider answers. Spend that happened is
then never lost when the caller's transaction is not committed (a crashed worker, an error
after the call), and quotas see it at once. Transcripts and the audit event stay in the
caller's transaction.

With an output model (structured output), every answer is validated against it, except a
turn that only calls tools (``ModelRequest.tools``): the caller runs them and asks again. An answer
that does not validate is sent back on the same route with the problems listed, up to
``max_repairs`` times; if it still does not validate the call ends as ``invalid`` and no
answer is returned, so unvalidated output never reaches the caller.

Each attempt's request and answer are stored redacted in ``model_transcript`` (``redaction``)
unless transcripts are turned off; the provider always receives the request as written.

Before anything is called, the organization's model spend quotas are checked (``quota``);
a call over quota raises ``QuotaExceededError`` and writes nothing.

A call can also carry its own spend limit (``max_cost_nanos``, e.g. an agent's per-execution
limit). Before each attempt the gateway bounds the prompt's tokens from above
(``prompt_bound``) and lowers ``max_tokens`` so that the attempt cannot cost more than what
is left; when not even ``MIN_OUTPUT_TOKENS`` fit, it makes no further attempt and the call
ends as ``over_budget``.
"""

import json
import time
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.model_gateway import pricing, quota, redaction, routing
from mos.model_gateway.models import ModelTranscript, ModelUsage
from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.providers.bedrock import BedrockProvider
from mos.model_gateway.providers.fake import FakeProvider
from mos.model_gateway.types import (
    NO_ATTRIBUTION,
    Attribution,
    Completion,
    Message,
    ModelRequest,
    Provider,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
    ToolCall,
)

# Prompt tokens are bounded by the UTF-8 bytes of everything sent (byte-level tokenizers
# encode at least one byte per token) plus this allowance for the provider's own framing:
# roles, and the instructions it adds for structured output and tools (286 tokens for tools
# on Claude Opus 5.5). The allowance is an estimate,
# so the recorded cost is still compared with the limit (``Generation.over_limit``).
PROMPT_ALLOWANCE_TOKENS = 2_000
# An attempt that cannot afford this many output tokens is not made.
MIN_OUTPUT_TOKENS = 256

REPAIR_PROMPT = (
    "Your previous answer did not match the required JSON schema. Problems:\n{problems}\n"
    "Reply again with only the corrected JSON."
)
# Statuses that end a call with the attempt's own status; "failed" becomes "unavailable".
_FINAL = frozenset({"succeeded", "refused", "rejected", "invalid"})


@dataclass(frozen=True)
class Attempt:
    route: Route
    status: str  # succeeded | refused | invalid | failed | rejected
    usage_id: UUID
    cost_nanos: int
    error_kind: str | None = None


@dataclass(frozen=True)
class Generation:
    generation_id: UUID
    # The answer, when the call succeeded or the model refused. Never an answer that did not
    # validate against the output model.
    completion: Completion | None
    route: Route | None
    attempts: tuple[Attempt, ...] = field(default_factory=tuple)
    # The validated answer when the call named an output model and succeeded.
    parsed: BaseModel | None = None
    # The call's spend limit, and whether it stopped the call before an answer.
    max_cost_nanos: int | None = None
    stopped_by_limit: bool = False

    @property
    def status(self) -> str:
        """succeeded, refused, rejected, invalid, over_budget when the spend limit left no
        room for the next attempt, or unavailable when the last attempt failed (every route
        was unavailable, or a repair hit an outage)."""
        if self.stopped_by_limit:
            return "over_budget"
        last = self.attempts[-1].status if self.attempts else "failed"
        return last if last in _FINAL else "unavailable"

    @property
    def rejected(self) -> bool:
        return self.status == "rejected"

    @property
    def cost_nanos(self) -> int:
        return sum(a.cost_nanos for a in self.attempts)

    @property
    def over_limit(self) -> bool:
        """The recorded cost exceeded the limit: the prompt bound was wrong. Never expected;
        callers report it."""
        return self.max_cost_nanos is not None and self.cost_nanos > self.max_cost_nanos


class UnknownTaskTypeError(ValueError):
    pass


@dataclass(frozen=True)
class _Tried:
    attempt: Attempt
    completion: Completion | None = None
    parsed: BaseModel | None = None
    problems: str = ""


@dataclass
class _Call:
    """The attempts of one ``generate`` call."""

    session: AsyncSession
    ctx: OrgContext
    brand_id: UUID | None
    generation_id: UUID
    output: type[BaseModel] | None
    max_cost_nanos: int | None = None
    attribution: Attribution = NO_ATTRIBUTION
    attempts: list[Attempt] = field(default_factory=list)

    def remaining(self) -> int | None:
        if self.max_cost_nanos is None:
            return None
        return self.max_cost_nanos - sum(a.cost_nanos for a in self.attempts)


class Gateway:
    def __init__(
        self,
        providers: dict[str, Provider],
        table: routing.RoutingTable,
        prices: pricing.PriceTable,
        *,
        max_repairs: int = 1,
        quotas: quota.QuotaDefaults | None = None,
        transcripts: bool = True,
        ledger: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        missing = sorted({r.provider for r in table.all_routes()} - set(providers))
        if missing:
            raise ValueError(f"routes use unconfigured providers: {', '.join(missing)}")
        if max_repairs < 0:
            raise ValueError("max_repairs must not be negative")
        prices.require_routes(table.all_routes())
        self._providers = providers
        self._table = table
        self._prices = prices
        self._max_repairs = max_repairs
        self._quotas = quotas or quota.QuotaDefaults()
        self._transcripts = transcripts
        self._ledger = ledger
        if self._quotas.currency != prices.currency:
            raise ValueError("quotas and prices must use the same currency")

    @property
    def currency(self) -> str:
        """The currency of every recorded cost."""
        return self._prices.currency

    def primary_route(self, task_type: str) -> str:
        """``provider/model`` of the task type's first route, with the routing version (for
        eval records)."""
        routes = self._table.for_task(task_type)
        if not routes:
            raise UnknownTaskTypeError(f"no routes for task type {task_type!r}")
        return f"{routes[0].provider}/{routes[0].model} (routing v{self._table.version})"

    async def generate(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: ModelRequest,
        *,
        brand_id: UUID | None = None,
        output: type[BaseModel] | None = None,
        max_cost_nanos: int | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
    ) -> Generation:
        routes = self._table.for_task(request.task_type)
        if not routes:
            raise UnknownTaskTypeError(f"no routes for task type {request.task_type!r}")
        if max_cost_nanos is not None and max_cost_nanos <= 0:
            raise ValueError("max_cost_nanos must be positive")
        # Raises QuotaExceededError before anything is called or written.
        await quota.check(session, ctx, self._quotas)
        if output is not None:
            request = replace(request, output_schema=output.model_json_schema())
        call = _Call(session, ctx, brand_id, uuid7(), output, max_cost_nanos, attribution)
        tried: _Tried | None = None
        stopped = False
        for route in routes:
            first = await self._attempt(call, route, request)
            if first is None:
                stopped = True
                break
            tried = first
            if tried.attempt.status == "failed":
                continue
            repaired = request
            for _ in range(self._max_repairs):
                if tried.attempt.status != "invalid" or tried.completion is None:
                    break
                repaired = _with_repair(repaired, tried.completion, tried.problems)
                again = await self._attempt(call, route, repaired)
                if again is None:
                    stopped = True
                    break
                tried = again
            if stopped or tried.attempt.status != "failed":
                break
            # A repair hit an outage: the next route starts again from the original request.

        answered = (
            not stopped and tried is not None and tried.attempt.status in ("succeeded", "refused")
        )
        generation = Generation(
            call.generation_id,
            tried.completion if answered and tried else None,
            tried.attempt.route if answered and tried else None,
            tuple(call.attempts),
            tried.parsed if answered and tried else None,
            max_cost_nanos,
            stopped,
        )
        served = generation.route
        await audit.record(
            session,
            ctx,
            "model.generation",
            "model_generation",
            call.generation_id,
            {
                "task_type": request.task_type,
                "status": generation.status,
                "provider": served.provider if served else None,
                "model": served.model if served else None,
                "attempts": len(call.attempts),
                "structured": output is not None,
                "cost_nanos": generation.cost_nanos,
                "max_cost_nanos": max_cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return generation

    async def _attempt(self, call: _Call, route: Route, request: ModelRequest) -> _Tried | None:
        """One provider call, validated and recorded; None when the call's spend limit
        leaves no room for it (nothing is called or recorded)."""
        remaining = call.remaining()
        if remaining is not None:
            price = self._prices.price(route.provider, route.model)
            assert price is not None  # noqa: S101 (checked for every route at construction)
            cap = request.max_tokens or route.max_tokens
            affordable = price.max_output(prompt_bound(request), remaining, cap)
            if affordable < min(MIN_OUTPUT_TOKENS, cap):
                return None
            request = replace(request, max_tokens=affordable)
        started = time.monotonic()
        try:
            completion = await self._providers[route.provider].complete(route, request)
        except ProviderUnavailableError as exc:
            attempt = await self._record(
                call, request, route, started, "failed", error=(exc.kind, exc.detail)
            )
            return _Tried(attempt)
        except ProviderRejectedError as exc:
            attempt = await self._record(
                call, request, route, started, "rejected", error=(exc.kind, exc.detail)
            )
            return _Tried(attempt)
        if completion.stop_reason == "refusal":
            attempt = await self._record(call, request, route, started, "refused", completion)
            return _Tried(attempt, completion)
        if call.output is None or completion.tool_calls:
            attempt = await self._record(call, request, route, started, "succeeded", completion)
            return _Tried(attempt, completion)
        try:
            parsed = call.output.model_validate_json(completion.text)
        except ValidationError as exc:
            problems = _problems(exc)
            attempt = await self._record(
                call,
                request,
                route,
                started,
                "invalid",
                completion,
                error=("schema_mismatch", problems),
            )
            return _Tried(attempt, completion, problems=problems)
        attempt = await self._record(call, request, route, started, "succeeded", completion)
        return _Tried(attempt, completion, parsed)

    async def _record(
        self,
        call: _Call,
        request: ModelRequest,
        route: Route,
        started: float,
        status: str,
        completion: Completion | None = None,
        *,
        error: tuple[str, str] | None = None,
    ) -> Attempt:
        price = self._prices.price(route.provider, route.model)
        assert price is not None  # noqa: S101 (checked for every route at construction)
        usage = completion.usage if completion else None
        cost = price.cost(usage) if usage else 0
        ctx = call.ctx
        row = ModelUsage(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=call.brand_id,
            generation_id=call.generation_id,
            attempt=len(call.attempts) + 1,
            task_type=request.task_type,
            provider=route.provider,
            model=route.model,
            effort=route.effort,
            routing_version=self._table.version,
            status=status,
            error_kind=error[0][:40] if error else None,
            error_detail=(error[1][:300] or None) if error else None,
            stop_reason=completion.stop_reason[:40] if completion else None,
            refusal_category=completion.refusal_category if completion else None,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cache_write_5m_tokens=usage.cache_write_5m_tokens if usage else 0,
            cache_write_1h_tokens=usage.cache_write_1h_tokens if usage else 0,
            cache_read_tokens=usage.cache_read_tokens if usage else 0,
            cost_nanos=cost,
            currency=self._prices.currency,
            price_version=self._prices.version,
            provider_request_id=completion.provider_request_id if completion else None,
            latency_ms=int((time.monotonic() - started) * 1000),
            requested_by_type=ctx.actor_type if ctx.actor_type in ("user", "agent") else "system",
            requested_by_ref=str(ctx.actor_id) if ctx.actor_id else None,
            department=call.attribution.department,
            agent_ref=call.attribution.agent_ref,
            task_id=call.attribution.task_id,
            workflow_instance_id=call.attribution.workflow_instance_id,
            workflow_key=call.attribution.workflow_key,
        )
        if self._ledger is not None:
            async with tenant_session(ctx, self._ledger) as own:
                own.add(row)
        else:
            call.session.add(row)
            await call.session.flush()
        if self._transcripts:
            call.session.add(_transcript(row, request, completion))
            await call.session.flush()
        attempt = Attempt(route, status, row.id, cost, error[0] if error else None)
        call.attempts.append(attempt)
        return attempt


TRANSCRIPT_MAX_CHARS = 200_000


def _transcript(
    usage: ModelUsage, request: ModelRequest, completion: Completion | None
) -> ModelTranscript:
    counts: dict[str, int] = {}
    truncated = False

    def clean(text: str) -> str:
        nonlocal truncated
        result = redaction.redact(text)
        for kind, n in result.counts.items():
            counts[kind] = counts.get(kind, 0) + n
        if len(result.text) > TRANSCRIPT_MAX_CHARS:
            truncated = True
            return result.text[:TRANSCRIPT_MAX_CHARS]
        return result.text

    def calls(tool_calls: tuple[ToolCall, ...]) -> list[dict[str, Any]]:
        return [
            {"id": c.id, "name": c.name, "arguments": clean(_json(c.arguments))} for c in tool_calls
        ]

    system = clean(request.system)
    messages: list[dict[str, Any]] = []
    for m in request.messages:
        entry: dict[str, Any] = {"role": m.role, "text": clean(m.text)}
        if m.tool_calls:
            entry["tool_calls"] = calls(m.tool_calls)
        if m.tool_results:
            entry["tool_results"] = [
                {"call_id": r.call_id, "content": clean(r.content), "is_error": r.is_error}
                for r in m.tool_results
            ]
        messages.append(entry)
    answer = clean(completion.text) if completion else None
    answer_calls = calls(completion.tool_calls) if completion and completion.tool_calls else None
    return ModelTranscript(
        id=uuid7(),
        organization_id=usage.organization_id,
        brand_id=usage.brand_id,
        usage_id=usage.id,
        system=system,
        messages=messages,
        answer=answer,
        tool_calls=answer_calls,
        structured=request.output_schema is not None,
        redactions=counts,
        redaction_version=redaction.VERSION,
        truncated=truncated,
    )


def prompt_bound(request: ModelRequest) -> int:
    """An upper bound on the request's prompt tokens (see ``PROMPT_ALLOWANCE_TOKENS``):
    every byte sent, tools and replayed tool turns included."""
    size = len(request.system.encode())
    for m in request.messages:
        size += len(m.text.encode())
        if m.provider_content is not None:
            size += len(_json(list(m.provider_content)).encode())
        size += sum(len(_json([c.id, c.name, c.arguments]).encode()) for c in m.tool_calls)
        size += sum(len(r.call_id.encode()) + len(r.content.encode()) for r in m.tool_results)
    if request.output_schema is not None:
        size += len(_json(request.output_schema).encode())
    for tool in request.tools:
        size += len(_json([tool.name, tool.description, tool.input_schema]).encode())
    return size + PROMPT_ALLOWANCE_TOKENS


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _with_repair(request: ModelRequest, answer: Completion, problems: str) -> ModelRequest:
    """The request again, with the invalid answer and what was wrong with it."""
    return replace(
        request,
        messages=(
            *request.messages,
            Message("assistant", answer.text),
            Message("user", REPAIR_PROMPT.format(problems=problems)),
        ),
    )


def _problems(exc: ValidationError) -> str:
    """Where and what, without the offending values (they may hold customer data)."""
    lines = [
        f"- {'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
        for e in exc.errors(include_input=False, include_url=False)[:10]
    ]
    return "\n".join(lines)


def build_gateway(
    settings: Settings, ledger: async_sessionmaker[AsyncSession] | None = None
) -> Gateway:
    """The gateway for this process. The fake provider is for local and CI only. ``ledger``
    commits each attempt's cost on its own (see the module docstring)."""
    if settings.model_gateway == "fake":
        if settings.environment in {"staging", "production"}:
            raise ValueError("the fake model provider is for local and CI only")
        return Gateway(
            {"fake": FakeProvider()},
            routing.fake_table(),
            pricing.standard_prices(),
            quotas=_quotas(settings),
            transcripts=settings.model_transcripts,
            ledger=ledger,
        )
    if settings.anthropic_api_key is None:
        raise ValueError("MOS_ANTHROPIC_API_KEY is required for the anthropic model gateway")
    client = anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key.get_secret_value(),
        timeout=settings.model_timeout_seconds,
        max_retries=settings.model_max_retries,
    )
    # The backup route signs with the process's AWS credentials (the ECS task role), or
    # AWS_BEARER_TOKEN_BEDROCK when set; without either it is reported as unavailable.
    backup = anthropic.AsyncAnthropicBedrock(
        aws_region=settings.bedrock_region,
        timeout=settings.model_timeout_seconds,
        max_retries=settings.model_max_retries,
    )
    return Gateway(
        {"anthropic": AnthropicProvider(client), "bedrock": BedrockProvider(backup)},
        routing.standard_table(),
        pricing.standard_prices(),
        quotas=_quotas(settings),
        transcripts=settings.model_transcripts,
        ledger=ledger,
    )


def _quotas(settings: Settings) -> quota.QuotaDefaults:
    return quota.QuotaDefaults(settings.model_daily_quota_minor, settings.model_monthly_quota_minor)
