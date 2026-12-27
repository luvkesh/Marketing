"""Users and memberships."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam import roles as custom_roles
from mos.iam.auth import Claims
from mos.iam.models import AppUser, CustomRole, Invitation, Membership
from mos.iam.permissions import CUSTOM, ROLES, permissions_for


async def upsert_user(session: AsyncSession, claims: Claims) -> AppUser:
    # Every API request resolves its caller here, so the usual case (the user exists) is one
    # read; the insert runs only for someone new.
    find = select(AppUser).where(
        AppUser.oidc_issuer == claims.issuer, AppUser.oidc_subject == claims.subject
    )
    user = await session.scalar(find)
    if user is None:
        # A new user's first page load sends several requests at once; ON CONFLICT lets
        # them all create-or-find the same row instead of failing on the unique constraint.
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
        user = await session.scalar(find)
    assert user is not None  # noqa: S101 (inserted or already present above)
    # A name the person gave themselves (Preferences) stays; a sign-in only fills a gap.
    user.email, user.name = claims.email, user.name or claims.name
    await session.flush()
    if user.status != "active":
        raise ProblemError(403, "user_disabled", "user is disabled")
    return user


@dataclass(frozen=True)
class MembershipView:
    membership: Membership
    email: str
    name: str | None
    custom_role_name: str | None = None


NAME_MAX = 80


async def set_own_name(
    maker: async_sessionmaker[AsyncSession], user_id: UUID, name: str | None
) -> str | None:
    """The person's own name, shown to their teammates instead of only their email. Blank
    clears it. The change goes into each organization's activity history they belong to."""
    cleaned = " ".join((name or "").split()) or None
    if cleaned is not None and len(cleaned) > NAME_MAX:
        raise ProblemError(
            422,
            "validation_failed",
            "name too long",
            f"Keep your name to {NAME_MAX} characters or fewer.",
        )
    async with user_session(user_id, maker) as session:
        user = await session.get(AppUser, user_id)
        if user is None:
            raise not_found("user")
        before = user.name
        user.name = cleaned
        orgs = list(
            await session.scalars(
                select(Membership.organization_id)
                .where(Membership.user_id == user_id, Membership.status == "active")
                .order_by(Membership.organization_id)
            )
        )
    if before != cleaned:
        for org_id in orgs:
            ctx = OrgContext(org_id=org_id, actor_type="user", actor_id=user_id, user_id=user_id)
            async with tenant_session(ctx, maker) as session:
                await audit.record(
                    session,
                    ctx,
                    "user.name_changed",
                    "user",
                    user_id,
                    {"before": {"name": before}, "after": {"name": cleaned}},
                )
    return cleaned


async def member_permissions(session: AsyncSession, membership: Membership) -> frozenset[str]:
    """What a membership's role grants: the built-in matrix, or the custom role's current
    version (backlog 9.1.2)."""
    if membership.role == CUSTOM and membership.custom_role_id is not None:
        return await custom_roles.permissions_of(
            session, membership.organization_id, membership.custom_role_id
        )
    return permissions_for(membership.role)


def invitation_exceeds(
    invitation: Invitation,
    *,
    role: str,
    permissions: frozenset[str],
    brand_ids: frozenset[UUID] | None,
) -> bool:
    """Whether an invitation gives more than someone with this role, these permissions and
    these brands may give: the same rules as when it was made (``create_invitation``). Only
    owners invite owners, nobody grants permissions they lack, and a member limited to some
    brands invites to those at most, never to every brand."""
    if invitation.role == "owner" and role != "owner":
        return True
    if not permissions_for(invitation.role) <= permissions:
        return True
    return brand_ids is not None and (
        invitation.brand_ids is None or not set(invitation.brand_ids) <= brand_ids
    )


async def revoke_invitations_of_role_holders(
    session: AsyncSession, ctx: OrgContext, role_id: UUID, *, now: datetime
) -> list[UUID]:
    """After an own role is narrowed: every active holder's open invitations that now give
    more than the role holds are withdrawn (``revoke_invitations_beyond``)."""
    holders = await session.scalars(
        select(Membership)
        .where(
            Membership.organization_id == ctx.org_id,
            Membership.custom_role_id == role_id,
            Membership.status == "active",
        )
        .order_by(Membership.id)
    )
    revoked: list[UUID] = []
    for holder in list(holders):
        revoked += await revoke_invitations_beyond(session, ctx, holder, now=now)
    return revoked


async def revoke_invitations_beyond(
    session: AsyncSession, ctx: OrgContext, membership: Membership, *, now: datetime
) -> list[UUID]:
    """Withdraws the open invitations ``membership``'s person made that they could no longer
    make: all of them once they are no longer an active member, otherwise those that give
    more than their role and brands now hold. A removed or narrowed member's link would
    otherwise bring them, or someone they chose, back with what they lost."""
    rows = await session.scalars(
        select(Invitation)
        .where(
            Invitation.organization_id == membership.organization_id,
            Invitation.invited_by == membership.user_id,
            Invitation.status == "pending",
        )
        .order_by(Invitation.id)
        .with_for_update()
    )
    active = membership.status == "active"
    perms = await member_permissions(session, membership) if active else frozenset[str]()
    brands = frozenset(membership.brand_ids) if membership.brand_ids is not None else None
    revoked: list[UUID] = []
    for invitation in rows:
        if active and not invitation_exceeds(
            invitation, role=membership.role, permissions=perms, brand_ids=brands
        ):
            continue
        invitation.status, invitation.revoked_at = "revoked", now
        await session.flush()
        await audit.record(
            session,
            ctx,
            "invitation.revoked",
            "invitation",
            invitation.id,
            {"reason": "inviter_removed" if not active else "inviter_narrowed"},
        )
        revoked.append(invitation.id)
    return revoked


async def someone_else_holds(
    session: AsyncSession, org_id: UUID, brand_id: UUID, permission: str, *, besides: UUID
) -> bool:
    """Whether an active member other than ``besides``, who can see ``brand_id``, holds
    ``permission``. Decides the one-person-team exception to "creator is not the final
    reviewer" (ADR-030): the creator may approve their own request only when this is False.
    Plain code over memberships and roles, never a model."""
    rows = await session.scalars(
        select(Membership)
        .join(AppUser, AppUser.id == Membership.user_id)
        .where(
            Membership.organization_id == org_id,
            Membership.status == "active",
            AppUser.status == "active",
            Membership.user_id != besides,
        )
        .order_by(Membership.id)
    )
    for membership in rows:
        if membership.brand_ids is not None and brand_id not in membership.brand_ids:
            continue
        if permission in await member_permissions(session, membership):
            return True
    return False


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
        permissions=await member_permissions(session, membership),
        brand_ids=frozenset(membership.brand_ids) if membership.brand_ids is not None else None,
    )


async def list_members(session: AsyncSession, ctx: OrgContext) -> list[MembershipView]:
    rows = (
        await session.execute(
            select(Membership, AppUser.email, AppUser.name, CustomRole.name)
            .join(AppUser, AppUser.id == Membership.user_id)
            .outerjoin(CustomRole, CustomRole.id == Membership.custom_role_id)
            .where(Membership.organization_id == ctx.org_id)
            .order_by(AppUser.email, Membership.id)
        )
    ).all()
    return [MembershipView(m, email, name, role_name) for m, email, name, role_name in rows]


async def _lock_members(session: AsyncSession, org_id: UUID) -> None:
    """Holds the organization's member-change lock until the transaction ends."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"members:{org_id}"}
    )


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
    custom_role_id: UUID | None = None,
) -> Membership:
    """Changes a member. Nobody grants a role, built-in or custom, with permissions they do
    not hold, nor changes a member who holds permissions they do not (backlog 9.1.2). The
    same goes for brands: a manager limited to some brands changes only members limited to
    brands among those, and gives those brands at most. The caller checked that the new
    brands are the organization's (``mos.tenancy.invitations.check_brands``)."""
    # One member change per organization at a time: two Super Admins stepping down at the
    # same moment would each still count the other and leave the business without one.
    await _lock_members(session, ctx.org_id)
    membership = await session.get(Membership, membership_id, with_for_update=True)
    if membership is None or membership.organization_id != ctx.org_id:
        raise not_found("membership")
    if role is not None and custom_role_id is not None:
        raise ProblemError(
            422, "validation_failed", "give either a built-in role or a custom role, not both"
        )
    touches_owner = membership.role == "owner" or role == "owner"
    if touches_owner and ctx.role != "owner":
        raise ProblemError(403, "forbidden", "only owners can grant or change owner access")
    if role is not None and role not in ROLES:
        raise ProblemError(422, "validation_failed", f"unknown role '{role}'")
    granted: frozenset[str] | None = None
    if custom_role_id is not None:
        found = await custom_roles.active_role(session, ctx.org_id, custom_role_id)
        if found is None:
            raise not_found("role")
        granted = await custom_roles.permissions_of(session, ctx.org_id, found.id)
    elif role is not None:
        granted = permissions_for(role)
    if not (await member_permissions(session, membership)) <= ctx.permissions:
        raise ProblemError(
            403, "exceeds_own_permissions", "this member holds permissions you do not"
        )
    if ctx.brand_ids is not None:
        theirs = membership.brand_ids
        if theirs is None or not set(theirs) <= ctx.brand_ids:
            raise ProblemError(403, "exceeds_own_brands", "this member works on brands you do not")
        if brand_ids_set and (brand_ids is None or not set(brand_ids) <= ctx.brand_ids):
            raise ProblemError(
                403, "exceeds_own_brands", "you can only give access to the brands you work on"
            )
    if granted is not None and not granted <= ctx.permissions:
        lacking = sorted(granted - ctx.permissions)
        raise ProblemError(
            403,
            "exceeds_own_permissions",
            f"you cannot grant permissions you do not hold: {', '.join(lacking)}",
            lacking,
        )
    if status == "revoked" and ctx.user_id is not None and membership.user_id == ctx.user_id:
        # Nobody leaves a business on their own (owner, 2026-12-23): someone else on the team
        # who may manage members removes them.
        raise ProblemError(
            403,
            "cannot_remove_self",
            "you cannot remove yourself; ask someone else who manages the team to remove you",
        )
    new_role = CUSTOM if custom_role_id is not None else role
    restoring = status == "active" and membership.status != "active"
    if restoring and new_role is None and membership.role == CUSTOM:
        # Restored into their own role only while it is in use: a retired role gives no
        # rights, so they would be a member who can open nothing.
        kept = (
            await custom_roles.active_role(session, ctx.org_id, membership.custom_role_id)
            if membership.custom_role_id is not None
            else None
        )
        if kept is None:
            raise ProblemError(
                409,
                "role_archived",
                "their own role was retired; choose another role for them to restore them",
            )
    losing_owner = membership.role == "owner" and (
        (new_role is not None and new_role != "owner") or status == "revoked"
    )
    if losing_owner and await _active_owner_count(session, ctx.org_id) <= 1:
        raise ProblemError(409, "last_owner", "an organization must keep at least one owner")

    before = {
        "role": membership.role,
        "custom_role_id": str(membership.custom_role_id) if membership.custom_role_id else None,
        "status": membership.status,
        "brand_ids": membership.brand_ids,
    }
    if new_role is not None:
        membership.role = new_role
        membership.custom_role_id = custom_role_id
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
                "custom_role_id": str(membership.custom_role_id)
                if membership.custom_role_id
                else None,
                "status": membership.status,
                "brand_ids": [str(b) for b in membership.brand_ids]
                if membership.brand_ids
                else None,
            },
        },
    )
    # What they invited others into may now be more than they hold (or they are gone).
    await revoke_invitations_beyond(session, ctx, membership, now=datetime.now(UTC))
    return membership
