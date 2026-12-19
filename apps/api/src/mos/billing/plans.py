"""An organization's plan and how much of each limit it uses now (backlog 9.2.2), for the
"Plan and usage" page. The limits are enforced where the work starts (``mos.plans``); this
only reads."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.model_gateway import quota
from mos.plans import service as plans
from mos.plans.models import Plan
from mos.publishing import service as publishing
from mos.tenancy import invitations
from mos.tenancy.models import Brand


@dataclass(frozen=True)
class LimitUse:
    limit: plans.Limit
    used: int
    allowed: int | None


@dataclass(frozen=True)
class PlanStatus:
    plan: Plan
    since: datetime | None
    limits: list[LimitUse]
    ai_currency: str
    month_starts_at: datetime
    month_resets_at: datetime


async def status(
    session: AsyncSession,
    ctx: OrgContext,
    defaults: quota.QuotaDefaults,
    now: datetime | None = None,
) -> PlanStatus:
    now = now or datetime.now(UTC)
    current = await plans.current(session, ctx.org_id)
    brands = await session.scalar(
        select(func.count())
        .select_from(Brand)
        .where(Brand.organization_id == ctx.org_id, Brand.status == "active")
    )
    month = next(
        s for s in await quota.statuses(session, ctx, defaults, now) if s.period == "month"
    )
    ai_minor = -(-month.used_nanos // quota.to_nanos(1, current.plan.ai_currency))
    used: dict[plans.Limit, int] = {
        "seats": await invitations.seats_taken(session, ctx.org_id, now),
        "brands": int(brands or 0),
        "ai_spend_month_minor": ai_minor,
        "posts_month": await publishing.posts_in_month(session, ctx, now),
    }
    return PlanStatus(
        plan=current.plan,
        since=current.assigned.set_at if current.assigned is not None else None,
        limits=[LimitUse(k, used[k], current.allowed(k)) for k in used],
        ai_currency=current.plan.ai_currency,
        month_starts_at=month.starts_at,
        month_resets_at=month.resets_at,
    )
