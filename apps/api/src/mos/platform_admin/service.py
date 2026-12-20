"""Listing organizations, suspending or resuming them, and the back office's reads of one
organization: its people, brands, plan history and audit trail. Sessions come from the
platform role's session maker (``mos_platform``, migrations 0033 and 0305). Reads of one
organization set the session to it first, so row-level security scopes them as for the app.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError, not_found
from mos.data_rights.deletion import OPEN
from mos.data_rights.models import OrgDeletion
from mos.iam.models import AppUser, CustomRole, Invitation, Membership
from mos.plans.models import DEFAULT_PLAN, OrganizationPlan
from mos.tenancy.models import Brand, Organization

Status = Literal["active", "suspended"]


@dataclass(frozen=True)
class Tenant:
    organization: Organization
    brands: int
    members: int
    # When a scheduled deletion purges it, if one is open.
    purge_after: datetime | None


async def list_tenants(session: AsyncSession) -> list[Tenant]:
    brands = (
        select(Brand.organization_id, func.count().label("n"))
        .group_by(Brand.organization_id)
        .subquery()
    )
    members = (
        select(Membership.organization_id, func.count().label("n"))
        .where(Membership.status == "active")
        .group_by(Membership.organization_id)
        .subquery()
    )
    deletions = (
        select(OrgDeletion.organization_id, OrgDeletion.purge_after)
        .where(OrgDeletion.status.in_(OPEN))
        .subquery()
    )
    rows = (
        await session.execute(
            select(
                Organization,
                func.coalesce(brands.c.n, 0),
                func.coalesce(members.c.n, 0),
                deletions.c.purge_after,
            )
            .outerjoin(brands, brands.c.organization_id == Organization.id)
            .outerjoin(members, members.c.organization_id == Organization.id)
            .outerjoin(deletions, deletions.c.organization_id == Organization.id)
            .order_by(Organization.created_at.desc(), Organization.id)
        )
    ).all()
    return [Tenant(org, int(b), int(m), purge) for org, b, m, purge in rows]


async def tenant(session: AsyncSession, org_id: UUID) -> Tenant:
    found = next((t for t in await list_tenants(session) if t.organization.id == org_id), None)
    if found is None:
        raise not_found("organization")
    return found


def given_reason(reason: str) -> str:
    """The reason an operator gave, trimmed; spaces alone are not a reason."""
    trimmed = reason.strip()
    if len(trimmed) < 3:
        raise ProblemError(422, "validation_failed", "give a reason of at least 3 characters")
    return trimmed


async def set_status(
    session: AsyncSession, org_id: UUID, status: Status, *, reason: str, admin: str
) -> None:
    """Suspends (members lose access and the Action Gateway refuses every action) or
    resumes an organization, recorded in that organization's audit log as the platform."""
    reason = given_reason(reason)
    org = await session.get(Organization, org_id)
    if org is None:
        raise not_found("organization")
    if org.status == "deleted":
        raise ProblemError(409, "organization_deleted", "this organization has been deleted")
    if org.status == status:
        raise ProblemError(409, f"already_{status}", f"this organization is already {status}")
    # The audit chain is appended within the organization's scope (RLS).
    await set_tenant(session, org_id, None)
    org.status = status
    await session.flush()
    ctx = OrgContext(org_id=org_id, actor_type="platform", actor_id=None)
    action = "org.suspended" if status == "suspended" else "org.resumed"
    await audit.record(
        session, ctx, action, "organization", org_id, {"reason": reason, "admin": admin}
    )


# --- the back office (organization list extras and one organization's pages) ----------


@dataclass(frozen=True)
class Overview:
    """Per organization, for the list: its plan key, model spend since a time (per
    currency: nanos and calls) and when its audit log last recorded something."""

    plans: dict[UUID, str]
    costs: dict[UUID, dict[str, tuple[int, int]]]
    last_activity: dict[UUID, datetime]


async def overview(session: AsyncSession, since: datetime) -> Overview:
    """One query each across organizations (the functions and policy of migration 0305);
    the session must not be set to an organization."""
    newest = (
        select(OrganizationPlan.organization_id, OrganizationPlan.plan_key)
        .ext(distinct_on(OrganizationPlan.organization_id))
        .order_by(
            OrganizationPlan.organization_id,
            OrganizationPlan.set_at.desc(),
            OrganizationPlan.id.desc(),
        )
    )
    plans = {org: key for org, key in (await session.execute(newest)).all()}
    costs: dict[UUID, dict[str, tuple[int, int]]] = {}
    found = await session.execute(
        text(
            "SELECT organization_id, currency, cost_nanos, calls "
            "FROM mos_platform_month_costs(:since)"
        ),
        {"since": since},
    )
    for org, currency, nanos, calls in found.all():
        costs.setdefault(org, {})[str(currency)] = (int(nanos), int(calls))
    activity = await session.execute(
        text("SELECT organization_id, occurred_at FROM mos_platform_last_activity()")
    )
    return Overview(plans, costs, {org: at for org, at in activity.all()})


def plan_key(view: Overview, org_id: UUID) -> str:
    return view.plans.get(org_id, DEFAULT_PLAN)


@dataclass(frozen=True)
class Person:
    membership: Membership
    email: str
    name: str | None
    # The organization's own role's name, for members on a custom role.
    custom_role: str | None


async def open_organization(session: AsyncSession, org_id: UUID) -> Organization:
    """Sets the session to the organization (row-level security) for the reads below."""
    org = await session.get(Organization, org_id)
    if org is None:
        raise not_found("organization")
    await set_tenant(session, org_id, None)
    return org


async def brands(session: AsyncSession, org_id: UUID) -> list[Brand]:
    rows = await session.scalars(
        select(Brand).where(Brand.organization_id == org_id).order_by(Brand.created_at, Brand.id)
    )
    return list(rows.all())


async def people(session: AsyncSession, org_id: UUID) -> list[Person]:
    rows = await session.execute(
        select(Membership, AppUser.email, AppUser.name, CustomRole.name)
        .join(AppUser, AppUser.id == Membership.user_id)
        .outerjoin(
            CustomRole,
            (CustomRole.organization_id == Membership.organization_id)
            & (CustomRole.id == Membership.custom_role_id),
        )
        .where(Membership.organization_id == org_id)
        .order_by(Membership.created_at, Membership.id)
    )
    return [Person(m, email, name, role) for m, email, name, role in rows.all()]


async def open_invitations(session: AsyncSession, org_id: UUID, now: datetime) -> list[Invitation]:
    rows = await session.scalars(
        select(Invitation)
        .where(
            Invitation.organization_id == org_id,
            Invitation.status == "pending",
            Invitation.expires_at > now,
        )
        .order_by(Invitation.created_at, Invitation.id)
    )
    return list(rows.all())


async def plan_history(session: AsyncSession, org_id: UUID) -> list[OrganizationPlan]:
    rows = await session.scalars(
        select(OrganizationPlan)
        .where(OrganizationPlan.organization_id == org_id)
        .order_by(OrganizationPlan.set_at.desc(), OrganizationPlan.id.desc())
    )
    return list(rows.all())


@dataclass(frozen=True)
class AuditPage:
    events: list[AuditEvent]
    # Who each user actor is (actor_id -> email), for the events on this page.
    emails: dict[UUID, str]
    # Pass as ``before_seq`` for the next, older page; None: this is the oldest.
    next_before: int | None


async def audit_trail(
    session: AsyncSession,
    org_id: UUID,
    *,
    before_seq: int | None = None,
    limit: int = 50,
    action_prefix: str | None = None,
) -> AuditPage:
    """The organization's audit log, newest first, a page at a time."""
    where: list[Any] = [AuditEvent.organization_id == org_id]
    if before_seq is not None:
        where.append(AuditEvent.seq < before_seq)
    if action_prefix:
        escaped = action_prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(AuditEvent.action.like(f"{escaped}%", escape="\\"))
    rows = list(
        (
            await session.scalars(
                select(AuditEvent).where(*where).order_by(AuditEvent.seq.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    events = rows[:limit]
    users = {e.actor_id for e in events if e.actor_type == "user" and e.actor_id is not None}
    emails: dict[UUID, str] = {}
    if users:
        found = await session.execute(
            select(AppUser.id, AppUser.email).where(AppUser.id.in_(users))
        )
        emails = {uid: email for uid, email in found.all()}
    return AuditPage(events, emails, events[-1].seq if more and events else None)
