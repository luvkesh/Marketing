"""Asking for another plan (owner, 2026-12-22: "option to upgrade plan"). Until paying online
is built (backlog 9.2.3), a business's Super Admin (or anyone with ``org.update``) picks a
plan from the price list on Plan & usage; the platform operator sees the ask in the back
office and puts the business on that plan with ``service.assign``, which closes it. Nothing
here changes a plan or charges anybody. At most one ask is open per organization: asking
again changes the open one."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.plans import price_list, service
from mos.plans.credits import priced
from mos.plans.models import PlanRequest
from mos.plans.price_list import PlanPrice, PriceList

Billing = Literal["monthly", "yearly"]


@dataclass(frozen=True)
class Choice:
    plan: PlanPrice
    current: bool


async def open_request(session: AsyncSession, org_id: UUID) -> PlanRequest | None:
    found: PlanRequest | None = await session.scalar(
        select(PlanRequest).where(
            PlanRequest.organization_id == org_id, PlanRequest.status == "open"
        )
    )
    return found


async def choices(session: AsyncSession, org_id: UUID) -> tuple[PriceList, list[Choice]]:
    """The newest price list's plans, with the one the organization is on marked (by its
    price-list key, so a plan from an older version still counts as the same plan)."""
    prices = price_list.load()
    on = priced((await service.current(session, org_id)).plan.key)
    return prices, [Choice(p, on is not None and on.key == p.key) for p in prices.plans]


async def ask(
    session: AsyncSession, ctx: OrgContext, *, plan: str, billing: Billing, note: str | None
) -> PlanRequest:
    prices = price_list.load()
    wanted = next((p for p in prices.plans if p.key == plan), None)
    if wanted is None:
        raise not_found("plan")
    if billing == "yearly" and wanted.price_month_minor == 0:
        raise ProblemError(422, "validation_failed", "pay as you go has no yearly price")
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only a person can ask for a plan")
    now = await service.current(session, ctx.org_id)
    on = priced(now.plan.key)
    if on is not None and on.key == plan:
        raise ProblemError(409, "already_on_plan", "the organization is already on that plan")
    note = (note or "").strip() or None
    row = await open_request(session, ctx.org_id)
    if row is None:
        row = PlanRequest(
            organization_id=ctx.org_id,
            plan=plan,
            price_list_version=prices.version,
            from_plan=now.plan.key,
            billing=billing,
            note=note,
            status="open",
            requested_by=ctx.user_id,
        )
        session.add(row)
    else:
        row.plan, row.billing, row.note = plan, billing, note
        row.price_list_version, row.from_plan = prices.version, now.plan.key
        row.requested_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "org.plan_requested",
        "plan_request",
        row.id,
        {"plan": plan, "billing": billing, "current": now.plan.key, "note": note},
    )
    return row


async def withdraw(session: AsyncSession, ctx: OrgContext) -> None:
    row = await open_request(session, ctx.org_id)
    if row is None:
        raise not_found("plan request")
    row.status, row.closed_at, row.closed_by = "withdrawn", datetime.now(UTC), str(ctx.user_id)
    await session.flush()
    await audit.record(
        session, ctx, "org.plan_request_withdrawn", "plan_request", row.id, {"plan": row.plan}
    )


async def decline(session: AsyncSession, org_id: UUID, *, reason: str, admin: str) -> PlanRequest:
    """The platform operator closes a business's open ask without changing its plan (they
    talked and it stays, or the plan cannot be offered), with a reason for its audit log.
    Stored as withdrawn, closed by the operator's email. The caller has set the tenant."""
    reason = reason.strip()
    if len(reason) < 3:
        raise ProblemError(422, "validation_failed", "give a reason of at least 3 characters")
    row = await open_request(session, org_id)
    if row is None:
        raise not_found("plan request")
    row.status, row.closed_at, row.closed_by = "withdrawn", datetime.now(UTC), admin
    await session.flush()
    ctx = OrgContext(org_id=org_id, actor_type="platform", actor_id=None)
    await audit.record(
        session,
        ctx,
        "org.plan_request_declined",
        "plan_request",
        row.id,
        {"plan": row.plan, "reason": reason, "admin": admin},
    )
    return row


@dataclass(frozen=True)
class Declined:
    plan: str
    reason: str
    at: datetime


def _by_member(closed_by: str | None) -> bool:
    """A member's own take-back is closed by their user id; the operator's by their email."""
    try:
        UUID(closed_by or "")
    except ValueError:
        return False
    return True


async def last_declined(session: AsyncSession, org_id: UUID) -> Declined | None:
    """The business's latest ask when the platform operator declined it, with the reason they
    gave (kept in the audit log); None when it was closed any other way. The caller shows it
    only while no newer ask is open."""
    row = await session.scalar(
        select(PlanRequest)
        .where(PlanRequest.organization_id == org_id, PlanRequest.status != "open")
        .order_by(PlanRequest.closed_at.desc())
        .limit(1)
    )
    if row is None or row.status != "withdrawn" or row.closed_at is None:
        return None
    if _by_member(row.closed_by):
        return None
    event = await session.scalar(
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == org_id,
            AuditEvent.action == "org.plan_request_declined",
            AuditEvent.entity_id == row.id,
        )
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    )
    if event is None:
        return None
    return Declined(row.plan, str(event.data.get("reason") or ""), row.closed_at)


async def open_requests(session: AsyncSession) -> dict[UUID, PlanRequest]:
    """Every organization's open ask, for the operator's business list (platform role)."""
    rows = await session.scalars(select(PlanRequest).where(PlanRequest.status == "open"))
    return {r.organization_id: r for r in rows}
