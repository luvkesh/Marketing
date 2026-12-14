"""Listing organizations and suspending or resuming them. Sessions come from the platform
role's session maker (``mos_platform``, migration 0033)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError, not_found
from mos.data_rights.deletion import OPEN
from mos.data_rights.models import OrgDeletion
from mos.iam.models import Membership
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


async def set_status(
    session: AsyncSession, org_id: UUID, status: Status, *, reason: str, admin: str
) -> None:
    """Suspends (members lose access and the Action Gateway refuses every action) or
    resumes an organization, recorded in that organization's audit log as the platform."""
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
