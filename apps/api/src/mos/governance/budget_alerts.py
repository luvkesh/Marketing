"""Alerts when a budget's current window passes half, four fifths or all of its limit.

Deterministic: the thresholds come from ``mos.budget.pacing`` and each is told once per
person, budget, window and threshold. It lives here because the budget ledger and alerts
are siblings; the Action Gateway (a hold) and a spend sync call it after use changes.
"""

from collections.abc import Collection
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts import service as alerts
from mos.budget import pacing, usage
from mos.budget.models import Budget
from mos.core.db import OrgContext

# Who hears about it: the people who can change a budget's limit or rules.
PERMISSION = "governance.manage"

_TITLE = {
    50: "Half of a budget is used",
    80: "A budget is 80% used",
    100: "A budget has reached its limit",
}


async def after_use(
    session: AsyncSession,
    ctx: OrgContext,
    budget_ids: Collection[UUID] | None = None,
    now: datetime | None = None,
) -> int:
    """Tell the budget's managers about each threshold newly reached; returns how many
    alerts were new. ``budget_ids`` narrows it to the budgets a request touched; without
    it every active budget of the organization is looked at."""
    now = now or datetime.now(UTC)
    query = select(Budget).where(Budget.organization_id == ctx.org_id, Budget.status == "active")
    if budget_ids is not None:
        if not budget_ids:
            return 0
        query = query.where(Budget.id.in_(budget_ids))
    budgets = list((await session.scalars(query.order_by(Budget.id))).all())
    made = 0
    uses = await usage.current(session, budgets, now)
    for b in budgets:
        u = uses[b.id]
        if u is None:
            continue
        p = pacing.pace(
            start=u.window.start,
            end=u.window.end,
            limit_minor=u.limit_minor,
            used_minor=u.used_minor,
            ahead_minor=u.ahead_minor,
            spent_minor=u.estimated_minor + u.confirmed_minor,
            spent_through=u.spent_through,
            today=usage.today(b.time_zone, now),
        )
        if p.threshold is None:
            continue
        early = (
            f" At this rate it is spent by {p.runs_out_on.isoformat()} (a forecast)."
            if p.runs_out_on is not None
            else ""
        )
        page = f"/o/{ctx.org_id}/b/{b.brand_id}/budgets/{b.id}" if b.brand_id else "/"
        made += await alerts.notify_permission(
            session,
            ctx,
            PERMISSION,
            kind="budget_limit",
            title=_TITLE[p.threshold],
            body=f"{b.name}: {p.used_percent}% of its limit is used or held.{early}",
            link_path=page,
            # Only the highest threshold reached is told: a jump from 40% to 85% says 80%.
            source_key=f"budget:{b.id}:{u.window.start.isoformat()}:{p.threshold}",
            brand_id=b.brand_id,
            # A threshold is news about the budget: the manager whose own spend or sync
            # crossed it is told too, or a business with one manager never hears of it.
            include_actor=True,
        )
    return made
