"""Invitations to join an organization (backlog 1.2.5).

Someone who can manage members invites an email address with a role (and, optionally, the
brands the new member may act on). The answer carries a single-use secret once; only its
SHA-256 is kept. No email is sent yet (the email provider is decided in P5, OD-12): the
person who invites shares the link. The invited person opens it, signs in with the invited
address and accepts; only then do they become a member.

The same rules as changing a member apply: only owners invite owners, and inviting someone
as owner, admin or approver needs MFA step-up (checked by the route). People limited to some
brands can invite only to those brands. Every change is audited.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError, not_found
from mos.iam import service as iam
from mos.iam.models import AppUser, Invitation, Membership
from mos.iam.permissions import ROLES, permissions_for
from mos.plans import service as plans
from mos.tenancy.models import Brand, Organization

VALID_FOR = timedelta(days=7)
# Deliberately loose: the identity provider owns address validation; this only refuses
# values that cannot be an address at all.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL.fullmatch(email):
        raise ProblemError(422, "validation_failed", "not an email address")
    return email


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_open(invitation: Invitation, now: datetime) -> bool:
    return invitation.status == "pending" and invitation.expires_at > now


@dataclass(frozen=True)
class CreatedInvitation:
    invitation: Invitation
    # Shown once, to the person who invited; only its hash is stored.
    token: str
    # An open invitation to the same address was withdrawn by this one (its link stops working).
    replaced: bool = False


@dataclass(frozen=True)
class InvitationView:
    invitation: Invitation
    invited_by_email: str | None


async def check_brands(
    session: AsyncSession, ctx: OrgContext, brand_ids: list[UUID] | None
) -> list[UUID] | None:
    """The brands a person may be given: all of them (None) or some of this organization's.
    Nobody gives access to a brand they do not work on themselves, so a member limited to
    some brands gives those at most, and never all brands."""
    if brand_ids is None:
        if ctx.brand_ids is not None:
            raise ProblemError(
                403, "exceeds_own_brands", "you can only give access to the brands you work on"
            )
        return None
    unique = sorted(set(brand_ids))
    if not unique:
        raise ProblemError(422, "validation_failed", "choose at least one brand, or all brands")
    if ctx.brand_ids is not None and not set(unique) <= ctx.brand_ids:
        raise ProblemError(
            403, "exceeds_own_brands", "you can only give access to the brands you work on"
        )
    found = set(
        await session.scalars(
            select(Brand.id).where(Brand.organization_id == ctx.org_id, Brand.id.in_(unique))
        )
    )
    if found != set(unique):
        raise ProblemError(422, "unknown_brand", "a chosen brand is not in this organization")
    return unique


def check_may_withdraw(ctx: OrgContext, invitation: Invitation) -> None:
    """The same rules as for changing a member: only owners withdraw an owner invitation,
    nobody withdraws one that gives more than they hold, and a manager limited to some brands
    withdraws only invitations to brands among theirs (never to every brand)."""
    if invitation.role == "owner" and ctx.role != "owner":
        raise ProblemError(403, "forbidden", "only owners can withdraw an owner invitation")
    if not permissions_for(invitation.role) <= ctx.permissions:
        raise ProblemError(
            403,
            "exceeds_own_permissions",
            "this invitation gives permissions you do not hold",
        )
    if ctx.brand_ids is not None and (
        invitation.brand_ids is None or not set(invitation.brand_ids) <= ctx.brand_ids
    ):
        raise ProblemError(
            403, "exceeds_own_brands", "this invitation is for brands you do not work on"
        )


async def _is_member(session: AsyncSession, org_id: UUID, email: str) -> bool:
    found = await session.scalar(
        select(Membership.id)
        .join(AppUser, AppUser.id == Membership.user_id)
        .where(
            Membership.organization_id == org_id,
            Membership.status == "active",
            func.lower(AppUser.email) == email,
        )
    )
    return found is not None


async def create_invitation(
    session: AsyncSession,
    ctx: OrgContext,
    *,
    email: str,
    role: str,
    brand_ids: list[UUID] | None,
    now: datetime,
) -> CreatedInvitation:
    if ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people can invite people")
    address = normalize_email(email)
    if role not in ROLES:
        raise ProblemError(422, "validation_failed", f"unknown role '{role}'")
    if role == "owner" and ctx.role != "owner":
        raise ProblemError(403, "forbidden", "only owners can invite owners")
    # Nobody invites someone into more than they hold themselves (backlog 9.1.2).
    if not permissions_for(role) <= ctx.permissions:
        raise ProblemError(
            403, "exceeds_own_permissions", "you cannot grant permissions you do not hold"
        )
    brands = await check_brands(session, ctx, brand_ids)
    if await _is_member(session, ctx.org_id, address):
        raise ProblemError(409, "already_member", "this person is already a member")
    # A seat is taken by each active member and each open invitation to someone else.
    await plans.lock(session, ctx.org_id)
    await plans.check(
        session, ctx.org_id, "seats", await seats_taken(session, ctx.org_id, now, address)
    )

    # A newer invitation replaces an open one, so only the latest link works.
    replaced = False
    for old in await session.scalars(
        select(Invitation)
        .where(
            Invitation.organization_id == ctx.org_id,
            Invitation.email == address,
            Invitation.status == "pending",
        )
        .with_for_update()
    ):
        # Replacing withdraws the old link: allowed only to someone who could withdraw it.
        check_may_withdraw(ctx, old)
        old.status, old.revoked_at = "revoked", now
        replaced = True
        await session.flush()
        await audit.record(
            session, ctx, "invitation.revoked", "invitation", old.id, {"replaced": True}
        )

    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        organization_id=ctx.org_id,
        email=address,
        role=role,
        brand_ids=brands,
        token_hash=_hash(token),
        invited_by=ctx.user_id,
        status="pending",
        expires_at=now + VALID_FOR,
    )
    session.add(invitation)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "invitation.created",
        "invitation",
        invitation.id,
        # No address: the invitation row holds it (gone with the organization's purge), and
        # the history reads it from there (``about``).
        {
            "role": role,
            "brand_ids": [str(b) for b in brands] if brands is not None else None,
            "expires_at": invitation.expires_at.isoformat(),
        },
    )
    return CreatedInvitation(invitation, token, replaced)


async def list_invitations(session: AsyncSession, ctx: OrgContext) -> list[InvitationView]:
    """Open and expired invitations, newest first. Accepted ones are members now; revoked
    ones are in the audit log."""
    rows = (
        await session.execute(
            select(Invitation, AppUser.email)
            .outerjoin(AppUser, AppUser.id == Invitation.invited_by)
            .where(Invitation.organization_id == ctx.org_id, Invitation.status == "pending")
            .order_by(Invitation.created_at.desc(), Invitation.id.desc())
        )
    ).all()
    return [InvitationView(i, e) for i, e in rows]


async def revoke_invitation(
    session: AsyncSession, ctx: OrgContext, invitation_id: UUID, now: datetime
) -> Invitation:
    invitation = await session.get(Invitation, invitation_id, with_for_update=True)
    if invitation is None or invitation.organization_id != ctx.org_id:
        raise not_found("invitation")
    check_may_withdraw(ctx, invitation)
    if invitation.status != "pending":
        raise ProblemError(409, f"invitation_{invitation.status}", "the invitation is closed")
    invitation.status, invitation.revoked_at = "revoked", now
    await session.flush()
    await audit.record(session, ctx, "invitation.revoked", "invitation", invitation.id, {})
    return invitation


# --- the invited person ---------------------------------------------------------------------


@dataclass(frozen=True)
class InvitationPreview:
    organization_id: UUID
    organization_name: str
    email: str
    role: str
    brand_names: list[str] | None
    invited_by_email: str | None
    expires_at: datetime
    # Whether the person is signed in with the invited address (only they can accept).
    for_signed_in_person: bool


@dataclass(frozen=True)
class Accepted:
    organization_id: UUID
    organization_name: str
    role: str


async def _open(
    session: AsyncSession, org_id: UUID, invitation_id: UUID, token: str, now: datetime
) -> Invitation:
    """The invitation a link names, if its secret matches and it can still be accepted.
    A wrong secret, or an invitation of another organization, is not found."""
    invitation = await session.get(Invitation, invitation_id, with_for_update=True)
    if (
        invitation is None
        or invitation.organization_id != org_id
        or not hmac.compare_digest(invitation.token_hash, _hash(token))
    ):
        raise not_found("invitation")
    if invitation.status == "accepted":
        raise ProblemError(409, "invitation_accepted", "this invitation has already been used")
    if invitation.status == "revoked":
        raise ProblemError(409, "invitation_revoked", "this invitation was withdrawn")
    if invitation.expires_at <= now:
        raise ProblemError(
            409, "invitation_expired", "this invitation has expired; ask for a new one"
        )
    # Suspended by the platform operator: nobody joins until it is resumed, as nobody in it
    # reads or changes anything (``mos.api.deps``).
    org_status = await session.scalar(select(Organization.status).where(Organization.id == org_id))
    if org_status == "suspended":
        raise ProblemError(
            409,
            "organization_suspended",
            "this organization is suspended; nobody can join it until it is resumed",
        )
    return invitation


async def preview(
    maker: async_sessionmaker[AsyncSession],
    *,
    org_id: UUID,
    invitation_id: UUID,
    token: str,
    user_id: UUID,
    email: str,
    now: datetime,
) -> InvitationPreview:
    async with maker() as session, session.begin():
        # Scoped to the organization the link names, for this one invitation only.
        await set_tenant(session, org_id, user_id)
        invitation = await _open(session, org_id, invitation_id, token, now)
        organization = await session.get(Organization, org_id)
        if organization is None:
            raise not_found("invitation")
        inviter = await session.get(AppUser, invitation.invited_by)
        names: list[str] | None = None
        if invitation.brand_ids is not None:
            names = sorted(
                await session.scalars(
                    select(Brand.name).where(
                        Brand.organization_id == org_id, Brand.id.in_(invitation.brand_ids)
                    )
                )
            )
        return InvitationPreview(
            organization_id=org_id,
            organization_name=organization.name,
            email=invitation.email,
            role=invitation.role,
            brand_names=names,
            invited_by_email=inviter.email if inviter is not None else None,
            expires_at=invitation.expires_at,
            for_signed_in_person=email.strip().lower() == invitation.email,
        )


async def _inviter_may_still_give(session: AsyncSession, invitation: Invitation) -> bool:
    """Whether whoever made the invitation is still an active member who could make it now:
    the rules are checked again at acceptance, not only when it was made, since their role,
    permissions or brands may have shrunk, or they may have been removed, meanwhile."""
    inviter = await session.scalar(
        select(Membership)
        .join(AppUser, AppUser.id == Membership.user_id)
        .where(
            Membership.organization_id == invitation.organization_id,
            Membership.user_id == invitation.invited_by,
            Membership.status == "active",
            AppUser.status == "active",
        )
    )
    if inviter is None:
        return False
    return not iam.invitation_exceeds(
        invitation,
        role=inviter.role,
        permissions=await iam.member_permissions(session, inviter),
        brand_ids=frozenset(inviter.brand_ids) if inviter.brand_ids is not None else None,
    )


async def accept(
    maker: async_sessionmaker[AsyncSession],
    *,
    org_id: UUID,
    invitation_id: UUID,
    token: str,
    user_id: UUID,
    email: str,
    now: datetime,
) -> Accepted:
    async with maker() as session, session.begin():
        await set_tenant(session, org_id, user_id)
        invitation = await _open(session, org_id, invitation_id, token, now)
        if email.strip().lower() != invitation.email:
            raise ProblemError(
                403,
                "wrong_account",
                "this invitation is for another email address; sign in with that address",
                {"invited_email": invitation.email},
            )
        if await _inviter_may_still_give(session, invitation):
            return await _join(session, invitation, org_id=org_id, user_id=user_id, now=now)
        # Withdrawn for good (committed when this block ends), so the link stays dead
        # even if the inviter's rights come back later.
        invitation.status, invitation.revoked_at = "revoked", now
        await session.flush()
        await audit.record(
            session,
            OrgContext(org_id=org_id, actor_type="system", actor_id=None),
            "invitation.revoked",
            "invitation",
            invitation.id,
            {"reason": "inviter_no_longer_may_invite"},
        )
    # The same answer as for any withdrawn invitation, which is what it now is.
    raise ProblemError(
        409,
        "invitation_revoked",
        "this invitation was withdrawn: whoever sent it can no longer give this access",
        {"reason": "inviter_no_longer_may_invite"},
    )


async def _join(
    session: AsyncSession, invitation: Invitation, *, org_id: UUID, user_id: UUID, now: datetime
) -> Accepted:
    """Makes the invited person a member with the invitation's role and brands."""
    ctx = OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=user_id,
        user_id=user_id,
        role=invitation.role,
    )
    membership = await session.scalar(
        select(Membership)
        .where(Membership.organization_id == org_id, Membership.user_id == user_id)
        .with_for_update()
    )
    after = {
        "role": invitation.role,
        "status": "active",
        "brand_ids": [str(b) for b in invitation.brand_ids]
        if invitation.brand_ids is not None
        else None,
        "invitation_id": str(invitation.id),
    }
    if membership is None or membership.status != "active":
        await plans.lock(session, org_id)
        await plans.check(session, org_id, "seats", await active_members(session, org_id))
    if membership is None:
        membership = Membership(
            organization_id=org_id,
            user_id=user_id,
            role=invitation.role,
            brand_ids=invitation.brand_ids,
            status="active",
        )
        session.add(membership)
        await session.flush()
        await audit.record(session, ctx, "membership.created", "membership", membership.id, after)
    elif membership.status == "active":
        raise ProblemError(409, "already_member", "you are already a member")
    else:
        # Someone removed earlier and invited again.
        before = {"role": membership.role, "status": membership.status}
        membership.role = invitation.role
        # Invitations give built-in roles: an own role held before goes.
        membership.custom_role_id = None
        membership.brand_ids = invitation.brand_ids
        membership.status = "active"
        await session.flush()
        await audit.record(
            session,
            ctx,
            "membership.updated",
            "membership",
            membership.id,
            {"before": before, "after": after},
        )
    invitation.status = "accepted"
    invitation.accepted_by, invitation.accepted_at = user_id, now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "invitation.accepted",
        "invitation",
        invitation.id,
        {"membership_id": str(membership.id)},
    )
    organization = await session.get(Organization, org_id)
    return Accepted(org_id, organization.name if organization else "", invitation.role)


async def active_members(session: AsyncSession, org_id: UUID) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == org_id, Membership.status == "active")
    )
    return int(count or 0)


async def seats_taken(
    session: AsyncSession, org_id: UUID, now: datetime, email: str | None = None
) -> int:
    """Active members and open invitations to other addresses (one being replaced does not
    count twice)."""
    pending = await session.scalar(
        select(func.count())
        .select_from(Invitation)
        .where(
            Invitation.organization_id == org_id,
            Invitation.status == "pending",
            Invitation.expires_at > now,
            *([Invitation.email != email] if email is not None else []),
        )
    )
    return await active_members(session, org_id) + int(pending or 0)
