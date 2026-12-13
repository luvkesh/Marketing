"""``Gateway.generate``: try each route of the task type in order, record every attempt in
``model_usage`` with its exact cost, and move on only when a provider is unavailable.

Refusals and invalid requests end the call: a refusal is the model's answer (the caller
escalates it to a person), and a request one provider rejects as invalid is not retried on
another. Nothing here raises after writing: the caller commits the session, so failed
attempts are kept in the ledger, then reports the outcome.
"""

import time
from dataclasses import dataclass, field
from uuid import UUID

import anthropic
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.model_gateway import pricing, routing
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.providers.fake import FakeProvider
from mos.model_gateway.types import (
    Completion,
    ModelRequest,
    Provider,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
)


@dataclass(frozen=True)
class Attempt:
    route: Route
    status: str  # succeeded | refused | failed | rejected
    usage_id: UUID
    cost_nanos: int
    error_kind: str | None = None


@dataclass(frozen=True)
class Generation:
    generation_id: UUID
    completion: Completion | None
    route: Route | None
    attempts: tuple[Attempt, ...] = field(default_factory=tuple)

    @property
    def status(self) -> str:
        """succeeded, refused, rejected, or unavailable when every route failed."""
        return self.attempts[-1].status if self.completion or self.rejected else "unavailable"

    @property
    def rejected(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].status == "rejected"

    @property
    def cost_nanos(self) -> int:
        return sum(a.cost_nanos for a in self.attempts)


class UnknownTaskTypeError(ValueError):
    pass


class Gateway:
    def __init__(
        self,
        providers: dict[str, Provider],
        table: routing.RoutingTable,
        prices: pricing.PriceTable,
    ) -> None:
        missing = sorted({r.provider for r in table.all_routes()} - set(providers))
        if missing:
            raise ValueError(f"routes use unconfigured providers: {', '.join(missing)}")
        prices.require_routes(table.all_routes())
        self._providers = providers
        self._table = table
        self._prices = prices

    async def generate(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: ModelRequest,
        *,
        brand_id: UUID | None = None,
    ) -> Generation:
        routes = self._table.for_task(request.task_type)
        if not routes:
            raise UnknownTaskTypeError(f"no routes for task type {request.task_type!r}")
        generation_id = uuid7()
        attempts: list[Attempt] = []
        result: Completion | None = None
        served: Route | None = None
        for number, route in enumerate(routes, start=1):
            started = time.monotonic()
            try:
                completion = await self._providers[route.provider].complete(route, request)
            except ProviderUnavailableError as exc:
                attempts.append(
                    await self._record(
                        session,
                        ctx,
                        brand_id,
                        generation_id,
                        number,
                        request,
                        route,
                        started,
                        status="failed",
                        error=(exc.kind, exc.detail),
                    )
                )
                continue
            except ProviderRejectedError as exc:
                attempts.append(
                    await self._record(
                        session,
                        ctx,
                        brand_id,
                        generation_id,
                        number,
                        request,
                        route,
                        started,
                        status="rejected",
                        error=(exc.kind, exc.detail),
                    )
                )
                break
            status = "refused" if completion.stop_reason == "refusal" else "succeeded"
            attempts.append(
                await self._record(
                    session,
                    ctx,
                    brand_id,
                    generation_id,
                    number,
                    request,
                    route,
                    started,
                    status=status,
                    completion=completion,
                )
            )
            result, served = completion, route
            break

        generation = Generation(generation_id, result, served, tuple(attempts))
        await audit.record(
            session,
            ctx,
            "model.generation",
            "model_generation",
            generation_id,
            {
                "task_type": request.task_type,
                "status": generation.status,
                "provider": served.provider if served else None,
                "model": served.model if served else None,
                "attempts": len(attempts),
                "cost_nanos": generation.cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return generation

    async def _record(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        brand_id: UUID | None,
        generation_id: UUID,
        attempt: int,
        request: ModelRequest,
        route: Route,
        started: float,
        *,
        status: str,
        completion: Completion | None = None,
        error: tuple[str, str] | None = None,
    ) -> Attempt:
        price = self._prices.price(route.provider, route.model)
        assert price is not None  # noqa: S101 (checked for every route at construction)
        usage = completion.usage if completion else None
        cost = price.cost(usage) if usage else 0
        row = ModelUsage(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            generation_id=generation_id,
            attempt=attempt,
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
        )
        session.add(row)
        await session.flush()
        return Attempt(route, status, row.id, cost, error[0] if error else None)


def build_gateway(settings: Settings) -> Gateway:
    """The gateway for this process. The fake provider is for local and CI only."""
    if settings.model_gateway == "fake":
        if settings.environment in {"staging", "production"}:
            raise ValueError("the fake model provider is for local and CI only")
        return Gateway({"fake": FakeProvider()}, routing.fake_table(), pricing.standard_prices())
    if settings.anthropic_api_key is None:
        raise ValueError("MOS_ANTHROPIC_API_KEY is required for the anthropic model gateway")
    client = anthropic.AsyncAnthropic(
        api_key=settings.anthropic_api_key.get_secret_value(),
        timeout=settings.model_timeout_seconds,
        max_retries=settings.model_max_retries,
    )
    return Gateway(
        {"anthropic": AnthropicProvider(client)},
        routing.standard_table(),
        pricing.standard_prices(),
    )
