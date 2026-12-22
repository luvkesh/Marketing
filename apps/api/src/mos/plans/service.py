"""Plans and limits (backlog 9.2.2): what an organization's plan allows, checked in code
before the work starts, like the model spend quotas (2.1.3).

Each check is given what is used now by the module that owns it (seats by tenancy, brands
by tenancy, posts by publishing, model spend by the model gateway's quota), so this module
reads nothing but the plan. Over a limit is refused with 409 ``plan_limit_reached`` naming
the limit, what is used, what the plan allows and the plan.

The checks are not reservations: two requests at the same moment can both pass a limit
with room for one. Seats and brands lock the organization's plan row first, so those two
are exact; posts and model spend can pass their monthly limit by what was already on its
way, as the model quotas can.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.plans.models import DEFAULT_PLAN, OrganizationPlan, Plan, PlanRequest

Limit = Literal["seats", "brands", "ai_spend_month_minor", "posts_month"]
LIMIT_NAMES: dict[Limit, str] = {
    "seats": "people in the organization",
    "brands": "brands",
    "ai_spend_month_minor": "AI spend this month",
    "posts_month": "posts this month",
}


@dataclass(frozen=True)
class CurrentPlan:
    plan: Plan
    assigned: OrganizationPlan | None

    def allowed(self, limit: Limit) -> int | None:
        value: int | None = getattr(self.plan, limit)
        return value


async def current(session: AsyncSession, org_id: UUID) -> CurrentPlan:
    """The organization's plan: its newest assignment, or the default plan."""
    assigned = await session.scalar(
        select(OrganizationPlan)
        .where(OrganizationPlan.organization_id == org_id)
        .order_by(OrganizationPlan.set_at.desc(), OrganizationPlan.id.desc())
        .limit(1)
    )
    key = assigned.plan_key if assigned is not None else DEFAULT_PLAN
    plan = await session.get(Plan, key)
    if plan is None:
        raise ProblemError(500, "plan_missing", f"the plan {key!r} is not in the catalogue")
    return CurrentPlan(plan, assigned)


async def lock(session: AsyncSession, org_id: UUID) -> None:
    """Serialise checks of one organization's seats and brands until the transaction ends,
    so two requests cannot both take the last place."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"mos.plans:{org_id}"},
    )


def enforce(plan: CurrentPlan, limit: Limit, used: int, adding: int = 1) -> None:
    """Refuse when ``used + adding`` would pass what the plan allows."""
    allowed = plan.allowed(limit)
    if allowed is None or used + adding <= allowed:
        return
    raise ProblemError(
        409,
        "plan_limit_reached",
        f"the {plan.plan.name} plan allows {allowed} {LIMIT_NAMES[limit]}",
        {"limit": limit, "used": used, "allowed": allowed, "plan": plan.plan.key},
    )


async def check(
    session: AsyncSession, org_id: UUID, limit: Limit, used: int, adding: int = 1
) -> None:
    enforce(await current(session, org_id), limit, used, adding)


async def plans(session: AsyncSession) -> list[Plan]:
    return list((await session.scalars(select(Plan).order_by(Plan.key))).all())


async def create_plan(
    session: AsyncSession,
    *,
    key: str,
    name: str,
    seats: int | None,
    brands: int | None,
    ai_spend_month_minor: int | None,
    posts_month: int | None,
    admin: str,
) -> Plan:
    if await session.get(Plan, key) is not None:
        raise ProblemError(409, "plan_exists", "a plan with this key exists; plans never change")
    plan = Plan(
        key=key,
        name=name,
        seats=seats,
        brands=brands,
        ai_spend_month_minor=ai_spend_month_minor,
        ai_currency="USD",
        posts_month=posts_month,
        created_by=admin,
    )
    session.add(plan)
    await session.flush()
    return plan


async def assign(
    session: AsyncSession, org_id: UUID, plan_key: str, *, reason: str, admin: str
) -> OrganizationPlan:
    """Put an organization on a plan, recorded in its audit log as the platform. The caller
    has set the tenant to ``org_id``. A lower plan does not remove anything already over its
    limits; it stops new seats, brands and work until the organization is back under."""
    reason = reason.strip()
    if len(reason) < 3:
        # Spaces alone are not a reason (the audit log would show an empty one).
        raise ProblemError(422, "validation_failed", "give a reason of at least 3 characters")
    plan = await session.get(Plan, plan_key)
    if plan is None:
        raise not_found("plan")
    before = await current(session, org_id)
    if before.plan.key == plan_key:
        # Nothing would change: no history entry and no audit event for a no-op.
        raise ProblemError(409, "already_on_plan", "the organization is already on that plan")
    row = OrganizationPlan(organization_id=org_id, plan_key=plan_key, reason=reason, set_by=admin)
    session.add(row)
    await session.flush()
    asked = await _close_request(session, org_id, admin)
    ctx = OrgContext(org_id=org_id, actor_type="platform", actor_id=None)
    await audit.record(
        session,
        ctx,
        "org.plan_set",
        "organization",
        org_id,
        {
            "plan": plan_key,
            "previous": before.plan.key,
            "reason": reason,
            "admin": admin,
            "request": str(asked.id) if asked is not None else None,
        },
    )
    return row


async def _close_request(session: AsyncSession, org_id: UUID, admin: str) -> PlanRequest | None:
    """The business's open ask for a plan (mos.plans.requests) is done once the operator sets
    a plan, whichever plan it is: the operator has answered it."""
    row: PlanRequest | None = await session.scalar(
        select(PlanRequest).where(
            PlanRequest.organization_id == org_id, PlanRequest.status == "open"
        )
    )
    if row is None:
        return None
    row.status, row.closed_at, row.closed_by = "done", datetime.now(UTC), admin
    await session.flush()
    return row
