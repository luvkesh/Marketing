from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from mos.api.deps import CurrentPrincipal, Maker, RecentSignIn, ensure_brand_access, require
from mos.api.schemas import (
    AuditEventOut,
    AuditPage,
    BrandCreate,
    BrandOut,
    ChainReportOut,
    MemberOut,
    MembershipSummary,
    MemberUpdate,
    MeOut,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
)
from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import not_found
from mos.iam import service as iam
from mos.iam.models import Membership
from mos.iam.permissions import PRIVILEGED_ROLES
from mos.tenancy import service as tenancy
from mos.tenancy.models import Brand, Organization

router = APIRouter(prefix="/api/v1")


@router.get("/me", response_model=MeOut, tags=["identity"])
async def me(principal: CurrentPrincipal, maker: Maker) -> MeOut:
    async with user_session(principal.user_id, maker) as session:
        rows = (
            await session.execute(
                select(Membership.organization_id, Organization.name, Membership.role)
                .join(Organization, Organization.id == Membership.organization_id)
                .where(Membership.user_id == principal.user_id, Membership.status == "active")
                .order_by(Organization.name)
            )
        ).all()
    return MeOut(
        id=principal.user_id,
        email=principal.email,
        memberships=[
            MembershipSummary(organization_id=o, organization_name=n, role=r) for o, n, r in rows
        ],
    )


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
    async with tenant_session(ctx, maker) as session:
        await iam.update_membership(
            session,
            ctx,
            membership_id,
            role=body.role,
            status=body.status,
            brand_ids=body.brand_ids,
            brand_ids_set="brand_ids" in body.model_fields_set,
        )
        # Granting a role that can approve, govern or administer needs MFA step-up. Checked
        # after the change is validated and authorized, so people are only asked for a
        # second factor when the change would go through; raising rolls it back.
        if body.role in PRIVILEGED_ROLES:
            sign_in.require("membership.grant_privileged_role")
        views = await iam.list_members(session, ctx)
    return _member_out(next(v for v in views if v.membership.id == membership_id))


@router.get("/orgs/{org_id}/audit", response_model=AuditPage, tags=["audit"])
async def list_audit(
    ctx: Annotated[OrgContext, Depends(require("audit.read"))],
    maker: Maker,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    async with tenant_session(ctx, maker) as session:
        rows = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.organization_id == ctx.org_id, AuditEvent.seq > after_seq)
                .order_by(AuditEvent.seq)
                .limit(limit + 1)
            )
        ).all()
    items = [AuditEventOut.model_validate(r) for r in rows[:limit]]
    return AuditPage(items=items, next_after_seq=items[-1].seq if len(rows) > limit else None)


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
