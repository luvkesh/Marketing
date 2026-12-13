"""Users and memberships."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam.auth import Claims
from mos.iam.models import AppUser, Membership
from mos.iam.permissions import ROLES, permissions_for


async def upsert_user(session: AsyncSession, claims: Claims) -> AppUser:
    # A new user's first page load sends several requests at once; ON CONFLICT lets them
    # all create-or-find the same row instead of failing on the unique constraint.
    await session.execute(
        insert(AppUser)
        .values(
            id=uuid7(),
            oidc_issuer=claims.issuer,
            oidc_subject=claims.subject,
            email=claims.email,
            name=claims.name,
            status="active",
        )
        .on_conflict_do_nothing(index_elements=["oidc_issuer", "oidc_subject"])
    )
    user = await session.scalar(
        select(AppUser).where(
            AppUser.oidc_issuer == claims.issuer, AppUser.oidc_subject == claims.subject
        )
    )
    assert user is not None  # noqa: S101 (inserted or already present above)
    user.email, user.name = claims.email, claims.name or user.name
    await session.flush()
    if user.status != "active":
        raise ProblemError(403, "user_disabled", "user is disabled")
    return user


@dataclass(frozen=True)
class MembershipView:
    membership: Membership
    email: str
    name: str | None


async def context_for(session: AsyncSession, org_id: UUID, user_id: UUID) -> OrgContext:
    """Resolve the caller's context in ``org_id``. Non-members get 404, not 403."""
    membership = await session.scalar(
        select(Membership).where(
            Membership.organization_id == org_id,
            Membership.user_id == user_id,
            Membership.status == "active",
        )
    )
    if membership is None:
        raise not_found("organization")
    return OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=user_id,
        user_id=user_id,
        role=membership.role,
        permissions=permissions_for(membership.role),
        brand_ids=frozenset(membership.brand_ids) if membership.brand_ids is not None else None,
    )


async def list_members(session: AsyncSession, ctx: OrgContext) -> list[MembershipView]:
    rows = (
        await session.execute(
            select(Membership, AppUser.email, AppUser.name)
            .join(AppUser, AppUser.id == Membership.user_id)
            .where(Membership.organization_id == ctx.org_id)
            .order_by(AppUser.email)
        )
    ).all()
    return [MembershipView(m, email, name) for m, email, name in rows]


async def _active_owner_count(session: AsyncSession, org_id: UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.organization_id == org_id,
                Membership.role == "owner",
                Membership.status == "active",
            )
        )
    ) or 0


async def update_membership(
    session: AsyncSession,
    ctx: OrgContext,
    membership_id: UUID,
    *,
    role: str | None,
    status: str | None,
    brand_ids: list[UUID] | None,
    brand_ids_set: bool,
) -> Membership:
    membership = await session.get(Membership, membership_id, with_for_update=True)
    if membership is None or membership.organization_id != ctx.org_id:
        raise not_found("membership")
    touches_owner = membership.role == "owner" or role == "owner"
    if touches_owner and ctx.role != "owner":
        raise ProblemError(403, "forbidden", "only owners can grant or change owner access")
    if role is not None and role not in ROLES:
        raise ProblemError(422, "validation_failed", f"unknown role '{role}'")
    losing_owner = membership.role == "owner" and (
        (role is not None and role != "owner") or status == "revoked"
    )
    if losing_owner and await _active_owner_count(session, ctx.org_id) <= 1:
        raise ProblemError(409, "last_owner", "an organization must keep at least one owner")

    before = {
        "role": membership.role,
        "status": membership.status,
        "brand_ids": membership.brand_ids,
    }
    if role is not None:
        membership.role = role
    if status is not None:
        membership.status = status
    if brand_ids_set:
        membership.brand_ids = brand_ids
    await session.flush()
    await audit.record(
        session,
        ctx,
        "membership.updated",
        "membership",
        membership.id,
        {
            "before": {
                k: (list(map(str, v)) if isinstance(v, list) else v) for k, v in before.items()
            },
            "after": {
                "role": membership.role,
                "status": membership.status,
                "brand_ids": [str(b) for b in membership.brand_ids]
                if membership.brand_ids
                else None,
            },
        },
    )
    return membership
