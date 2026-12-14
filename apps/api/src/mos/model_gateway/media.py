"""Image generation through the model gateway (backlog 4.2.4): ``MediaGateway.image`` tries
each media route in order, records every attempt in ``model_usage`` (task type
``media.image``, no tokens, the route's price per image) and moves on only when a provider
is unavailable; a provider that rejects the request ends the call.

As for text: the organization's model spend quotas are checked before anything is called
(``QuotaExceededError``), and a call can carry its own spend limit (``max_cost_nanos``): a
route whose price per image is more than what is left is not tried, and the call ends as
``over_budget``. Prices per image come from a versioned table (``media_prices.v*.yaml``);
every usage row stores the version it was priced with.

The provider that makes images for customers is open decision OD-16. Until it is chosen,
staging and production run with no media provider (``build_media_gateway`` returns None and
callers say generation is unavailable); local and CI use the deterministic fake.
Asynchronous video generation comes with the chosen provider.
"""

import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Final, Literal, Protocol
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.model_gateway import quota
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.pricing import NANOS_PER_MAJOR
from mos.model_gateway.types import (
    NO_ATTRIBUTION,
    Attribution,
    ProviderRejectedError,
    ProviderUnavailableError,
)

TASK_TYPE: Final = "media.image"
MEDIA_PRICES_FILE: Final = Path(__file__).parent / "media_prices.v1.yaml"
# Ratios the common image models offer (width:height).
ASPECT_RATIOS: Final = ("1:1", "4:5", "5:4", "2:3", "3:2", "9:16", "16:9", "21:9", "9:21")
MAX_PROMPT: Final = 2_000
MAX_SEED: Final = 4_294_967_294
ImageFormat = Literal["png", "jpeg"]


@dataclass(frozen=True)
class ImageRequest:
    """What to draw. The same request with the same seed asks for the same image."""

    prompt: str
    aspect_ratio: str = "1:1"
    negative_prompt: str | None = None
    seed: int = 0
    output_format: ImageFormat = "png"

    def __post_init__(self) -> None:
        if not self.prompt.strip() or len(self.prompt) > MAX_PROMPT:
            raise ValueError(f"the prompt needs 1 to {MAX_PROMPT} characters")
        if self.negative_prompt is not None and len(self.negative_prompt) > MAX_PROMPT:
            raise ValueError(f"the negative prompt takes at most {MAX_PROMPT} characters")
        if self.aspect_ratio not in ASPECT_RATIOS:
            raise ValueError(f"aspect ratio is one of {', '.join(ASPECT_RATIOS)}")
        if not 0 <= self.seed <= MAX_SEED:
            raise ValueError(f"the seed is 0 to {MAX_SEED}")


@dataclass(frozen=True)
class MediaRoute:
    provider: str
    model: str


@dataclass(frozen=True)
class GeneratedImage:
    content: bytes
    mime: str
    width: int
    height: int
    provider_request_id: str | None = None


class MediaProvider(Protocol):
    name: str
    # The terms its images are used under, for the asset's licence.
    terms: str

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage: ...


class _PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    model: str
    per_image: Decimal = Field(ge=0)
    source: str | None = None


class _PricesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    read_on: str
    models: list[_PriceIn]


@dataclass(frozen=True)
class MediaPrices:
    version: int
    currency: str
    per_image: dict[tuple[str, str], int]

    def price(self, route: MediaRoute) -> int | None:
        """Nanos per image."""
        return self.per_image.get((route.provider, route.model))


def parse_prices(data: object) -> MediaPrices:
    table = _PricesIn.model_validate(data)
    per_image: dict[tuple[str, str], int] = {}
    for m in table.models:
        nanos = m.per_image * NANOS_PER_MAJOR
        if nanos != nanos.to_integral_value():
            raise ValueError(f"{m.provider}/{m.model}: price is not whole nanos")
        per_image[(m.provider, m.model)] = int(nanos)
    return MediaPrices(table.version, table.currency, per_image)


def standard_media_prices() -> MediaPrices:
    return parse_prices(yaml.safe_load(MEDIA_PRICES_FILE.read_text()))


@dataclass(frozen=True)
class MediaAttempt:
    route: MediaRoute
    status: str  # succeeded | failed | rejected
    usage_id: UUID
    cost_nanos: int
    error_kind: str | None = None


@dataclass(frozen=True)
class ImageGeneration:
    generation_id: UUID
    image: GeneratedImage | None
    route: MediaRoute | None
    attempts: tuple[MediaAttempt, ...] = field(default_factory=tuple)
    stopped_by_limit: bool = False

    @property
    def status(self) -> str:
        """succeeded, rejected, over_budget (the spend limit left no room for a route), or
        unavailable (every route tried was unavailable)."""
        if self.image is not None:
            return "succeeded"
        if self.attempts and self.attempts[-1].status == "rejected":
            return "rejected"
        return "over_budget" if self.stopped_by_limit else "unavailable"

    @property
    def cost_nanos(self) -> int:
        return sum(a.cost_nanos for a in self.attempts)

    @property
    def error(self) -> str | None:
        last = self.attempts[-1] if self.attempts else None
        return None if last is None else last.error_kind


class MediaGateway:
    def __init__(
        self,
        providers: dict[str, MediaProvider],
        routes: list[MediaRoute],
        prices: MediaPrices,
        *,
        routing_version: int = 1,
        quotas: quota.QuotaDefaults | None = None,
        ledger: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        if not routes:
            raise ValueError("a media gateway needs at least one route")
        missing = sorted({r.provider for r in routes} - set(providers))
        if missing:
            raise ValueError(f"routes use unconfigured providers: {', '.join(missing)}")
        unpriced = [f"{r.provider}/{r.model}" for r in routes if prices.price(r) is None]
        if unpriced:
            raise ValueError(f"routes without a price: {', '.join(unpriced)}")
        self._providers = providers
        self._routes = routes
        self._prices = prices
        self._routing_version = routing_version
        self._quotas = quotas or quota.QuotaDefaults()
        self._ledger = ledger
        if self._quotas.currency != prices.currency:
            raise ValueError("quotas and prices must use the same currency")

    @property
    def currency(self) -> str:
        return self._prices.currency

    @property
    def routes(self) -> tuple[MediaRoute, ...]:
        return tuple(self._routes)

    @property
    def price_version(self) -> int:
        return self._prices.version

    def terms(self, route: MediaRoute) -> str:
        return self._providers[route.provider].terms

    def price(self, route: MediaRoute) -> int:
        found = self._prices.price(route)
        assert found is not None  # noqa: S101 (checked for every route at construction)
        return found

    async def image(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        request: ImageRequest,
        *,
        brand_id: UUID | None = None,
        max_cost_nanos: int | None = None,
        attribution: Attribution = NO_ATTRIBUTION,
    ) -> ImageGeneration:
        if max_cost_nanos is not None and max_cost_nanos <= 0:
            raise ValueError("max_cost_nanos must be positive")
        # Raises QuotaExceededError before anything is called or written.
        await quota.check(session, ctx, self._quotas)
        generation_id = uuid7()
        attempts: list[MediaAttempt] = []
        image: GeneratedImage | None = None
        served: MediaRoute | None = None
        stopped = False
        for route in self._routes:
            spent = sum(a.cost_nanos for a in attempts)
            if max_cost_nanos is not None and self.price(route) > max_cost_nanos - spent:
                stopped = True
                break
            started = time.monotonic()
            try:
                made = await self._providers[route.provider].image(route, request)
            except ProviderUnavailableError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "failed", attribution, error=(exc.kind, exc.detail),
                    )
                )  # fmt: skip
                continue
            except ProviderRejectedError as exc:
                attempts.append(
                    await self._record(
                        session, ctx, brand_id, generation_id, attempts, route, started,
                        "rejected", attribution, error=(exc.kind, exc.detail),
                    )
                )  # fmt: skip
                break
            attempts.append(
                await self._record(
                    session, ctx, brand_id, generation_id, attempts, route, started,
                    "succeeded", attribution, provider_request_id=made.provider_request_id,
                )
            )  # fmt: skip
            image, served = made, route
            break
        result = ImageGeneration(generation_id, image, served, tuple(attempts), stopped)
        await audit.record(
            session,
            ctx,
            "media.generation",
            "model_generation",
            generation_id,
            {
                "task_type": TASK_TYPE,
                "status": result.status,
                "provider": served.provider if served else None,
                "model": served.model if served else None,
                "attempts": len(attempts),
                "cost_nanos": result.cost_nanos,
                "max_cost_nanos": max_cost_nanos,
                "currency": self._prices.currency,
            },
        )
        return result

    async def _record(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        brand_id: UUID | None,
        generation_id: UUID,
        before: list[MediaAttempt],
        route: MediaRoute,
        started: float,
        status: str,
        attribution: Attribution,
        *,
        error: tuple[str, str] | None = None,
        provider_request_id: str | None = None,
    ) -> MediaAttempt:
        # Only a made image is billed.
        cost = self.price(route) if status == "succeeded" else 0
        row = ModelUsage(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            generation_id=generation_id,
            attempt=len(before) + 1,
            task_type=TASK_TYPE,
            provider=route.provider,
            model=route.model,
            effort="none",
            routing_version=self._routing_version,
            status=status,
            error_kind=error[0][:40] if error else None,
            error_detail=(error[1][:300] or None) if error else None,
            stop_reason=None,
            refusal_category=None,
            cost_nanos=cost,
            currency=self._prices.currency,
            price_version=self._prices.version,
            provider_request_id=provider_request_id,
            latency_ms=int((time.monotonic() - started) * 1000),
            requested_by_type=ctx.actor_type if ctx.actor_type in ("user", "agent") else "system",
            requested_by_ref=str(ctx.actor_id) if ctx.actor_id else None,
            department=attribution.department,
            agent_ref=attribution.agent_ref,
            task_id=attribution.task_id,
            workflow_instance_id=attribution.workflow_instance_id,
            workflow_key=attribution.workflow_key,
        )
        if self._ledger is not None:
            async with tenant_session(ctx, self._ledger) as own:
                own.add(row)
        else:
            session.add(row)
            await session.flush()
        return MediaAttempt(route, status, row.id, cost, error[0] if error else None)


def build_media_gateway(
    settings: Settings, ledger: async_sessionmaker[AsyncSession] | None = None
) -> MediaGateway | None:
    """The media gateway for this process, or None while no provider is chosen (OD-16).
    The fake provider is for local and CI only."""
    live = settings.environment in {"staging", "production"}
    chosen = settings.media_provider or ("none" if live else "fake")
    if chosen == "none":
        return None
    if live:
        raise ValueError("the fake media provider is for local and CI only")
    from mos.model_gateway.providers.fake_media import FakeMediaProvider

    return MediaGateway(
        {"fake": FakeMediaProvider()},
        [MediaRoute("fake", "fake-image-1")],
        standard_media_prices(),
        quotas=quota.QuotaDefaults(
            settings.model_daily_quota_minor, settings.model_monthly_quota_minor
        ),
        ledger=ledger,
    )
