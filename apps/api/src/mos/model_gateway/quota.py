"""Per-organization model spend quotas (backlog 2.1.3, COST_MODEL.md §4).

Each organization has a daily and a monthly limit in minor units of the price table's
currency: the newest ``model_quota`` row for the period, or the platform default. Spend is
the ledger: the sum of ``model_usage.cost_nanos`` since the period started (UTC days and
months). A call is refused with ``QuotaExceededError`` before any provider is called once
spend has reached either limit.

The check is not a reservation: calls already running when the limit is reached still
finish, so spend can pass the limit by what those calls cost. Reservations against a budget
come with the budget ledger (P7, E7.1), which this will move onto.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.model_gateway.models import ModelQuota, ModelUsage
from mos.plans import service as plans

Period = Literal["day", "month"]
Source = Literal["default", "organization", "plan"]
PERIODS: tuple[Period, ...] = ("day", "month")
# Nanos per minor unit for the currencies quotas may be set in: the price tables' currencies.
NANOS_PER_MINOR = {"USD": 10_000_000}


@dataclass(frozen=True)
class QuotaDefaults:
    """Limits for organizations that have not set their own. US cents."""

    day_minor: int = 2_500
    month_minor: int = 50_000
    currency: str = "USD"

    def limit(self, period: Period) -> int:
        return self.day_minor if period == "day" else self.month_minor


@dataclass(frozen=True)
class QuotaStatus:
    period: Period
    limit_minor: int
    currency: str
    source: Source
    used_nanos: int
    starts_at: datetime
    resets_at: datetime
    set_by: UUID | None = None
    set_at: datetime | None = None
    reason: str | None = None

    @property
    def limit_nanos(self) -> int:
        return to_nanos(self.limit_minor, self.currency)

    @property
    def exceeded(self) -> bool:
        return self.used_nanos >= self.limit_nanos


class QuotaExceededError(Exception):
    """The organization has used its model spend for the period. Nothing was called or
    recorded; try again after ``status.resets_at`` or raise the limit."""

    def __init__(self, status: QuotaStatus) -> None:
        super().__init__(f"model {status.period} quota reached")
        self.status = status


class QuotaChangeError(ValueError):
    pass


def to_nanos(minor: int, currency: str) -> int:
    return minor * NANOS_PER_MINOR[currency]


def window(period: Period, now: datetime) -> tuple[datetime, datetime]:
    """The UTC day or month containing ``now``."""
    now = now.astimezone(UTC)
    if period == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, start + timedelta(days=1)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = start.replace(year=start.year + 1, month=1) if start.month == 12 else None
    return start, following or start.replace(month=start.month + 1)


async def statuses(
    session: AsyncSession,
    ctx: OrgContext,
    defaults: QuotaDefaults,
    now: datetime | None = None,
) -> list[QuotaStatus]:
    now = now or datetime.now(UTC)
    result = []
    for period in PERIODS:
        start, end = window(period, now)
        used = await session.scalar(
            select(func.coalesce(func.sum(ModelUsage.cost_nanos), 0)).where(
                ModelUsage.organization_id == ctx.org_id, ModelUsage.created_at >= start
            )
        )
        own = await _current(session, ctx, period)
        source: Source
        if own is None:
            limit, currency, source = defaults.limit(period), defaults.currency, "default"
        else:
            limit, currency, source = own.limit_minor, own.currency, "organization"
        if period == "month":
            # The organization's plan caps its monthly spend, whatever its own quota says
            # (backlog 9.2.2).
            ceiling = (await plans.current(session, ctx.org_id)).plan
            if ceiling.ai_spend_month_minor is not None and to_nanos(
                ceiling.ai_spend_month_minor, ceiling.ai_currency
            ) < to_nanos(limit, currency):
                limit, currency, source = (
                    ceiling.ai_spend_month_minor,
                    ceiling.ai_currency,
                    "plan",
                )
        result.append(
            QuotaStatus(
                period=period,
                limit_minor=limit,
                currency=currency,
                source=source,
                used_nanos=int(used or 0),
                starts_at=start,
                resets_at=end,
                set_by=own.set_by if own else None,
                set_at=own.created_at if own else None,
                reason=own.reason if own else None,
            )
        )
    return result


async def check(
    session: AsyncSession, ctx: OrgContext, defaults: QuotaDefaults, now: datetime | None = None
) -> None:
    for status in await statuses(session, ctx, defaults, now):
        if status.exceeded:
            raise QuotaExceededError(status)


async def set_quota(
    session: AsyncSession,
    ctx: OrgContext,
    period: Period,
    limit_minor: int,
    currency: str,
    reason: str,
) -> ModelQuota:
    """A new limit for the period, effective immediately. People only: agents and services
    never change what they may spend."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise QuotaChangeError("only a person can change a model quota")
    if currency not in NANOS_PER_MINOR:
        raise QuotaChangeError(f"quotas are set in {', '.join(sorted(NANOS_PER_MINOR))}")
    if limit_minor < 0:
        raise QuotaChangeError("a quota cannot be negative")
    previous = await _current(session, ctx, period)
    row = ModelQuota(
        id=uuid7(),
        organization_id=ctx.org_id,
        period=period,
        limit_minor=limit_minor,
        currency=currency,
        reason=reason,
        set_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "model.quota_set",
        "model_quota",
        row.id,
        {
            "period": period,
            "limit_minor": limit_minor,
            "currency": currency,
            "previous_limit_minor": previous.limit_minor if previous else None,
            "reason": reason,
        },
    )
    await session.refresh(row)
    return row


async def _current(session: AsyncSession, ctx: OrgContext, period: str) -> ModelQuota | None:
    return await session.scalar(
        select(ModelQuota)
        .where(ModelQuota.organization_id == ctx.org_id, ModelQuota.period == period)
        .order_by(ModelQuota.created_at.desc(), ModelQuota.id.desc())
        .limit(1)
    )
