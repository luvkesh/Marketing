from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn, ensure_brand_access, require
from mos.api.schemas import (
    AuditEventOut,
    AuditPage,
    BrandCreate,
    BrandOut,
    BrandUpdate,
    ChainReportOut,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    InvitationPreviewOut,
    InvitationToken,
    MemberOut,
    MembershipSummary,
    MemberUpdate,
    MeOut,
    MyMembership,
    MyNameIn,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
    SecondApproverIn,
)
from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError, not_found
from mos.iam import roles as custom_roles
from mos.iam import service as iam
from mos.iam.models import AppUser, Invitation, Membership
from mos.iam.permissions import PRIVILEGED_ROLES, privileged
from mos.plans import service as plans
from mos.tenancy import invitations
from mos.tenancy import service as tenancy
from mos.tenancy.models import Brand, Organization

# Audit sequence numbers are BIGINT.
MAX_SEQ = 2**63 - 1

router = APIRouter(prefix="/api/v1")


@router.get("/me", response_model=MeOut, tags=["identity"])
async def me(principal: CurrentPrincipal, maker: Maker) -> MeOut:
    async with user_session(principal.user_id, maker) as session:
        rows = (
            await session.execute(
                select(Membership, Organization.name, Organization.status)
                .join(Organization, Organization.id == Membership.organization_id)
                .where(
                    Membership.user_id == principal.user_id,
                    Membership.status == "active",
                    # A deleted organization is gone for its former members.
                    Organization.status != "deleted",
                )
                .order_by(Organization.name)
            )
        ).all()
        memberships = []
        for membership, name, org_status in rows:
            # What the member may do, so pages offer only the controls their role allows:
            # the built-in matrix, or their organization's own role (read through the
            # member_read policy while no organization is chosen).
            role_name = None
            if membership.custom_role_id is not None:
                found = await custom_roles.active_role(
                    session, membership.organization_id, membership.custom_role_id
                )
                role_name = found.name if found is not None else None
            memberships.append(
                MyMembership(
                    organization_id=membership.organization_id,
                    organization_name=name,
                    role=membership.role,
                    role_name=role_name,
                    permissions=sorted(await iam.member_permissions(session, membership)),
                    brand_ids=membership.brand_ids,
                    organization_status="suspended" if org_status == "suspended" else "active",
                )
            )
        user = await session.get(AppUser, principal.user_id)
    return MeOut(
        id=principal.user_id,
        email=principal.email,
        name=user.name if user is not None else None,
        memberships=memberships,
    )


@router.patch("/me", response_model=MeOut, tags=["identity"])
async def set_my_name(body: MyNameIn, principal: CurrentPrincipal, maker: Maker) -> MeOut:
    """The person's own name, which their teammates see on Team and in the activity history."""
    await iam.set_own_name(maker, principal.user_id, body.name)
    return await me(principal, maker)


@router.post(
    "/orgs", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED, tags=["orgs"]
)
async def create_org(
    body: OrganizationCreate, principal: CurrentPrincipal, maker: Maker
) -> Organization:
    created = await tenancy.create_organization(
        owner_user_id=principal.user_id,
        name=body.name,
        brand_name=body.brand_name,
        default_currency=body.default_currency,
        country=body.country,
        timezone=body.timezone,
        maker=maker,
    )
    return created.organization


@router.get("/orgs/{org_id}", response_model=OrganizationOut, tags=["orgs"])
async def get_org(
    ctx: Annotated[OrgContext, Depends(require("org.read"))], maker: Maker
) -> Organization:
    async with tenant_session(ctx, maker) as session:
        org = await session.get(Organization, ctx.org_id)
    if org is None:
        raise not_found("organization")
    return org


@router.patch("/orgs/{org_id}", response_model=OrganizationOut, tags=["orgs"])
async def update_org(
    body: OrganizationUpdate,
    ctx: Annotated[OrgContext, Depends(require("org.update"))],
    maker: Maker,
) -> Organization:
    tenancy.whole_organization(ctx)
    changes = body.model_dump(exclude_unset=True)
    async with tenant_session(ctx, maker) as session:
        org = await session.get(Organization, ctx.org_id, with_for_update=True)
        if org is None:
            raise not_found("organization")
        before = {k: getattr(org, k) for k in changes}
        for key, value in changes.items():
            setattr(org, key, value)
        await audit.record(
            session,
            ctx,
            "organization.updated",
            "organization",
            org.id,
            {"before": before, "after": changes},
        )
    return org


@router.put("/orgs/{org_id}/second-approver", response_model=OrganizationOut, tags=["orgs"])
async def set_second_approver(
    body: SecondApproverIn,
    ctx: Annotated[OrgContext, Depends(require("governance.manage"))],
    recent: RecentSignIn,
    maker: Maker,
) -> Organization:
    """Whether someone other than the writer approves content (ADR-047): a member whose
    role holds the approve right may otherwise approve their own, with a tick. A Super Admin
    always may. Turning it off loosens a safeguard, so it asks for a recent sign-in code."""
    tenancy.whole_organization(ctx)
    if not body.required:
        recent.require("governance.manage")
    async with tenant_session(ctx, maker) as session:
        org = await session.get(Organization, ctx.org_id, with_for_update=True)
        if org is None:
            raise not_found("organization")
        if org.second_approver != body.required:
            before, org.second_approver = org.second_approver, body.required
            await audit.record(
                session,
                ctx,
                "organization.second_approver_set",
                "organization",
                org.id,
                {"before": before, "after": body.required},
            )
    return org


@router.get("/orgs/{org_id}/brands", response_model=list[BrandOut], tags=["brands"])
async def list_brands(
    ctx: Annotated[OrgContext, Depends(require("brand.read"))], maker: Maker
) -> list[Brand]:
    async with tenant_session(ctx, maker) as session:
        return await tenancy.list_brands(session, ctx)


@router.post(
    "/orgs/{org_id}/brands",
    response_model=BrandOut,
    status_code=status.HTTP_201_CREATED,
    tags=["brands"],
)
async def create_brand(
    body: BrandCreate,
    ctx: Annotated[OrgContext, Depends(require("brand.manage"))],
    maker: Maker,
) -> Brand:
    async with tenant_session(ctx, maker) as session:
        return await tenancy.create_brand(
            session,
            ctx,
            name=body.name,
            timezone=body.timezone,
            default_language=body.default_language,
        )


@router.get("/orgs/{org_id}/brands/{brand_id}", response_model=BrandOut, tags=["brands"])
async def get_brand(
    brand_id: UUID, ctx: Annotated[OrgContext, Depends(require("brand.read"))], maker: Maker
) -> Brand:
    ensure_brand_access(ctx, brand_id)
    async with tenant_session(ctx, maker) as session:
        brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


@router.patch("/orgs/{org_id}/brands/{brand_id}", response_model=BrandOut, tags=["brands"])
async def update_brand(
    brand_id: UUID,
    body: BrandUpdate,
    ctx: Annotated[OrgContext, Depends(require("brand.manage"))],
    maker: Maker,
) -> Brand:
    """The brand's time zone (the clock its calendar and posting times use) and language."""
    ensure_brand_access(ctx, brand_id)
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    async with tenant_session(ctx, maker) as session:
        return await tenancy.update_brand(session, ctx, brand_id, changes)


def _member_out(view: iam.MembershipView) -> MemberOut:
    m = view.membership
    return MemberOut(
        id=m.id,
        user_id=m.user_id,
        email=view.email,
        name=view.name,
        role=m.role,
        status=m.status,
        brand_ids=m.brand_ids,
        custom_role_id=m.custom_role_id,
        custom_role_name=view.custom_role_name,
    )


@router.get("/orgs/{org_id}/members", response_model=list[MemberOut], tags=["members"])
async def list_members(
    ctx: Annotated[OrgContext, Depends(require("members.read"))], maker: Maker
) -> list[MemberOut]:
    async with tenant_session(ctx, maker) as session:
        return [_member_out(v) for v in await iam.list_members(session, ctx)]


@router.patch("/orgs/{org_id}/members/{membership_id}", response_model=MemberOut, tags=["members"])
async def update_member(
    membership_id: UUID,
    body: MemberUpdate,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
    sign_in: RecentSignIn,
) -> MemberOut:
    brands_given = "brand_ids" in body.model_fields_set
    async with tenant_session(ctx, maker) as session:
        # The same rule as for an invitation: brands of this organization, and none the
        # caller does not work on (never "all brands" from a member limited to some).
        brand_ids = (
            await invitations.check_brands(session, ctx, body.brand_ids) if brands_given else None
        )
        current = await session.get(Membership, membership_id)
        was = (
            (current.role, current.custom_role_id, current.status)
            if current is not None and current.organization_id == ctx.org_id
            else None
        )
        restoring = was is not None and was[2] != "active" and body.status == "active"
        # Restoring someone into a role retired meanwhile would leave them with no rights.
        if (
            restoring
            and current is not None
            and current.role == "custom"
            and body.custom_role_id is None
            and body.role is None
            and (
                current.custom_role_id is None
                or await custom_roles.active_role(session, ctx.org_id, current.custom_role_id)
                is None
            )
        ):
            raise ProblemError(
                409, "role_archived", "their role was retired: give them another role first"
            )
        updated = await iam.update_membership(
            session,
            ctx,
            membership_id,
            role=body.role,
            status=body.status,
            brand_ids=brand_ids,
            brand_ids_set=brands_given,
            custom_role_id=body.custom_role_id,
        )
        if restoring:
            # Back on the team takes a seat again, as accepting an invitation does (open
            # invitations hold theirs). Counted without this member, who is the one added.
            await plans.lock(session, ctx.org_id)
            taken = await invitations.seats_taken(session, ctx.org_id, datetime.now(UTC))
            await plans.check(session, ctx.org_id, "seats", taken - 1)
        # Granting a role that can approve, govern or administer needs MFA step-up, and so
        # does bringing back a removed member who holds one. Keeping someone's role while
        # changing only their brands grants nothing. Checked after the change is validated
        # and authorized, so people are only asked for a second factor when the change would
        # go through; raising rolls it back. A custom role is privileged when it holds a
        # privileged permission (backlog 9.1.2).
        role_changed = was is None or (updated.role, updated.custom_role_id) != (was[0], was[1])
        holds_privileged = updated.role in PRIVILEGED_ROLES or (
            updated.role == "custom" and privileged(await iam.member_permissions(session, updated))
        )
        # Stepping down (a person lowering their own role, such as a Super Admin who becomes
        # an admin) grants nothing: nobody can give themselves rights they do not hold.
        own = updated.user_id == ctx.user_id and not restoring
        if (
            updated.status == "active"
            and holds_privileged
            and (role_changed or restoring)
            and not own
        ):
            sign_in.require("membership.grant_privileged_role")
        views = await iam.list_members(session, ctx)
    return _member_out(next(v for v in views if v.membership.id == membership_id))


def _invitation_out(
    invitation: Invitation, invited_by_email: str | None, now: datetime
) -> InvitationOut:
    status_now = invitation.status
    if status_now == "pending" and not invitations.is_open(invitation, now):
        status_now = "expired"
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        brand_ids=invitation.brand_ids,
        status=status_now,
        invited_by_email=invited_by_email,
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


@router.get("/orgs/{org_id}/invitations", response_model=list[InvitationOut], tags=["members"])
async def list_invitations(
    ctx: Annotated[OrgContext, Depends(require("members.read"))], maker: Maker
) -> list[InvitationOut]:
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        views = await invitations.list_invitations(session, ctx)
        return [_invitation_out(v.invitation, v.invited_by_email, now) for v in views]


@router.post(
    "/orgs/{org_id}/invitations",
    response_model=InvitationCreated,
    status_code=status.HTTP_201_CREATED,
    tags=["members"],
)
async def create_invitation(
    body: InvitationCreate,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
    principal: CurrentPrincipal,
    sign_in: RecentSignIn,
) -> InvitationCreated:
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        created = await invitations.create_invitation(
            session, ctx, email=body.email, role=body.role, brand_ids=body.brand_ids, now=now
        )
        # As for granting a role to a member: only once the invitation would be created.
        if body.role in PRIVILEGED_ROLES:
            sign_in.require("membership.grant_privileged_role")
        out = _invitation_out(created.invitation, principal.email, now)
    return InvitationCreated(invitation=out, token=created.token, replaced=created.replaced)


@router.post(
    "/orgs/{org_id}/invitations/{invitation_id}/revoke",
    response_model=InvitationOut,
    tags=["members"],
)
async def revoke_invitation(
    invitation_id: UUID,
    ctx: Annotated[OrgContext, Depends(require("members.manage"))],
    maker: Maker,
) -> InvitationOut:
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        invitation = await invitations.revoke_invitation(session, ctx, invitation_id, now)
        return _invitation_out(invitation, None, now)


@router.post("/invitations/preview", response_model=InvitationPreviewOut, tags=["members"])
async def preview_invitation(
    body: InvitationToken, principal: CurrentPrincipal, maker: Maker
) -> InvitationPreviewOut:
    """For the invited person, before they accept. Any signed-in person holding the link
    may see it; only the invited address can accept."""
    found = await invitations.preview(
        maker,
        org_id=body.organization_id,
        invitation_id=body.invitation_id,
        token=body.token,
        user_id=principal.user_id,
        email=principal.email,
        now=datetime.now(UTC),
    )
    return InvitationPreviewOut(
        organization_id=found.organization_id,
        organization_name=found.organization_name,
        email=found.email,
        role=found.role,
        brand_names=found.brand_names,
        invited_by_email=found.invited_by_email,
        expires_at=found.expires_at,
        for_signed_in_person=found.for_signed_in_person,
    )


@router.post("/invitations/accept", response_model=MembershipSummary, tags=["members"])
async def accept_invitation(
    body: InvitationToken, principal: CurrentPrincipal, maker: Maker
) -> MembershipSummary:
    accepted = await invitations.accept(
        maker,
        org_id=body.organization_id,
        invitation_id=body.invitation_id,
        token=body.token,
        user_id=principal.user_id,
        email=principal.email,
        now=datetime.now(UTC),
    )
    return MembershipSummary(
        organization_id=accepted.organization_id,
        organization_name=accepted.organization_name,
        role=accepted.role,
    )


async def _add_about(session: AsyncSession, items: list[AuditEventOut]) -> None:
    """What each entry is about, as it stands now: an invitation's address, a brand's or the
    organization's name. Entries no longer record these (an older one may, in ``data``)."""
    ids = {
        kind: {i.entity_id for i in items if i.entity_type == kind and i.entity_id}
        for kind in ("invitation", "brand", "organization")
    }
    found: dict[UUID, dict[str, str]] = {}
    if ids["invitation"]:
        for iid, email in await session.execute(
            select(Invitation.id, Invitation.email).where(Invitation.id.in_(ids["invitation"]))
        ):
            found[iid] = {"email": email}
    if ids["brand"]:
        for bid, name in await session.execute(
            select(Brand.id, Brand.name).where(Brand.id.in_(ids["brand"]))
        ):
            found[bid] = {"name": name}
    if ids["organization"]:
        for oid, name in await session.execute(
            select(Organization.id, Organization.name).where(
                Organization.id.in_(ids["organization"])
            )
        ):
            found[oid] = {"name": name}
    for item in items:
        if item.entity_id in found:
            item.about = found[item.entity_id]


@router.get("/orgs/{org_id}/audit", response_model=AuditPage, tags=["audit"])
async def list_audit(
    ctx: Annotated[OrgContext, Depends(require("audit.read"))],
    maker: Maker,
    after_seq: Annotated[int, Query(ge=0, le=MAX_SEQ)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    newest_first: bool = False,
    before_seq: Annotated[int | None, Query(ge=1, le=MAX_SEQ)] = None,
) -> AuditPage:
    """Oldest first from ``after_seq`` (exports and checks read the chain in order), or,
    with ``newest_first``, the latest entries before ``before_seq``: what a person reading
    the history wants on its first page. A person limited to some brands gets only the
    entries that name one of those brands (``seq`` then has gaps; the cursors still work)."""
    where = [AuditEvent.organization_id == ctx.org_id, *audit.visible_to(ctx)]
    if newest_first:
        if before_seq is not None:
            where.append(AuditEvent.seq < before_seq)
        order = AuditEvent.seq.desc()
    else:
        where.append(AuditEvent.seq > after_seq)
        order = AuditEvent.seq.asc()
    async with tenant_session(ctx, maker) as session:
        rows = (
            await session.scalars(select(AuditEvent).where(*where).order_by(order).limit(limit + 1))
        ).all()
        items = [AuditEventOut.model_validate(r) for r in rows[:limit]]
        await _add_about(session, items)
    more = len(rows) > limit
    if newest_first:
        return AuditPage(
            items=items, next_after_seq=None, next_before_seq=items[-1].seq if more else None
        )
    return AuditPage(items=items, next_after_seq=items[-1].seq if more else None)


@router.get("/orgs/{org_id}/audit/verify", response_model=ChainReportOut, tags=["audit"])
async def verify_audit(
    ctx: Annotated[OrgContext, Depends(require("audit.read"))], maker: Maker
) -> ChainReportOut:
    async with tenant_session(ctx, maker) as session:
        report = await audit.verify_chain(session, ctx.org_id)
    return ChainReportOut(
        ok=report.ok,
        events_checked=report.events_checked,
        first_broken_seq=report.first_broken_seq,
    )
