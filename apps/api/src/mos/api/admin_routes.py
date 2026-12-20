"""Platform admin API (backlog 1.7.1): the operator lists organizations and suspends or
resumes them, and keeps the plan catalogue and each organization's plan (9.2.2). Separate
from the product API: admin-audience tokens only, allow-listed subjects, a recent second
factor, and the ``mos_platform`` database role."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mos.api.deps import CurrentAdmin, PlatformMaker
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError
from mos.plans import credits
from mos.plans import service as plans
from mos.plans.models import Plan
from mos.platform_admin import service as platform

router = APIRouter(prefix="/admin/v1", tags=["platform admin"])


class TenantOut(BaseModel):
    id: UUID
    name: str
    status: Literal["active", "suspended", "deleted"]
    data_realm: str
    created_at: datetime
    brands: int
    members: int
    # When a scheduled deletion will purge it, while one is open.
    purge_after: datetime | None


class StatusChange(BaseModel):
    # Kept in the organization's audit log.
    reason: str = Field(min_length=3, max_length=500)


def _out(t: platform.Tenant) -> TenantOut:
    org = t.organization
    return TenantOut(
        id=org.id,
        name=org.name,
        status=org.status,
        data_realm=org.data_realm,
        created_at=org.created_at,
        brands=t.brands,
        members=t.members,
        purge_after=t.purge_after,
    )


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(admin: CurrentAdmin, maker: PlatformMaker) -> list[TenantOut]:
    async with maker() as session, session.begin():
        return [_out(t) for t in await platform.list_tenants(session)]


async def _change(
    admin: CurrentAdmin, maker: PlatformMaker, org_id: UUID, body: StatusChange, to: platform.Status
) -> TenantOut:
    async with maker() as session, session.begin():
        await platform.set_status(session, org_id, to, reason=body.reason, admin=admin.email)
    async with maker() as session, session.begin():
        return _out(await platform.tenant(session, org_id))


@router.post("/tenants/{org_id}/suspend", response_model=TenantOut)
async def suspend(
    org_id: UUID, body: StatusChange, admin: CurrentAdmin, maker: PlatformMaker
) -> TenantOut:
    """Members lose access to the organization and the Action Gateway refuses its actions
    until it is resumed."""
    return await _change(admin, maker, org_id, body, "suspended")


@router.post("/tenants/{org_id}/resume", response_model=TenantOut)
async def resume(
    org_id: UUID, body: StatusChange, admin: CurrentAdmin, maker: PlatformMaker
) -> TenantOut:
    return await _change(admin, maker, org_id, body, "active")


class PlanOut(BaseModel):
    key: str
    name: str
    seats: int | None
    brands: int | None
    ai_spend_month_minor: int | None = Field(description="Minor units of ai_currency.")
    ai_currency: str
    posts_month: int | None
    created_by: str
    created_at: datetime


class PlanIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    name: str = Field(min_length=2, max_length=80)
    seats: int | None = Field(default=None, ge=1, le=100_000)
    brands: int | None = Field(default=None, ge=1, le=10_000)
    ai_spend_month_minor: int | None = Field(default=None, ge=0, le=10**11)
    posts_month: int | None = Field(default=None, ge=0, le=10_000_000)


class PlanAssignment(BaseModel):
    plan_key: str = Field(max_length=40)
    reason: str = Field(min_length=3, max_length=500)


class AssignedOut(BaseModel):
    organization_id: UUID
    plan_key: str
    reason: str
    set_by: str
    set_at: datetime


def _plan(p: Plan) -> PlanOut:
    return PlanOut.model_validate(p, from_attributes=True)


@router.get("/plans", response_model=list[PlanOut])
async def list_plans(admin: CurrentAdmin, maker: PlatformMaker) -> list[PlanOut]:
    async with maker() as session, session.begin():
        return [_plan(p) for p in await plans.plans(session)]


@router.post("/plans", response_model=PlanOut, status_code=201)
async def create_plan(body: PlanIn, admin: CurrentAdmin, maker: PlatformMaker) -> PlanOut:
    """Add a plan. Plans never change: a new limit or price is a new plan."""
    async with maker() as session, session.begin():
        return _plan(await plans.create_plan(session, **body.model_dump(), admin=admin.email))


@router.put("/tenants/{org_id}/plan", response_model=AssignedOut)
async def set_plan(
    org_id: UUID, body: PlanAssignment, admin: CurrentAdmin, maker: PlatformMaker
) -> AssignedOut:
    """Put an organization on a plan (recorded in its audit log as the platform). A lower
    plan removes nothing; new seats, brands, posts and AI work wait until it is back under."""
    async with maker() as session, session.begin():
        await platform.tenant(session, org_id)
        await set_tenant(session, org_id, None)
        row = await plans.assign(
            session, org_id, body.plan_key, reason=body.reason, admin=admin.email
        )
        return AssignedOut.model_validate(row, from_attributes=True)


class CreditGrantIn(BaseModel):
    credits: int = Field(ge=1, le=10_000_000)
    source: Literal["pack", "trial", "adjustment"]
    # What the grant is for (an order or ticket reference): the same key grants once.
    key: str = Field(min_length=3, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9:._-]+$")
    expires_at: datetime | None = Field(default=None, description="None: they do not end.")
    note: str = Field(min_length=3, max_length=500)


class CreditGrantOut(BaseModel):
    id: UUID
    organization_id: UUID
    credits: int
    source: str
    key: str
    expires_at: datetime | None
    created_by: str
    created_at: datetime


@router.post("/tenants/{org_id}/credits", response_model=CreditGrantOut, status_code=201)
async def grant_credits(
    org_id: UUID, body: CreditGrantIn, admin: CurrentAdmin, maker: PlatformMaker
) -> CreditGrantOut:
    """Add credits to an organization (a pack, the trial or an adjustment), recorded in its
    audit log as the platform. The same key again returns the first grant unchanged."""
    if body.expires_at is not None and body.expires_at.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give expires_at with a time zone")
    async with maker() as session, session.begin():
        await platform.tenant(session, org_id)
        await set_tenant(session, org_id, None)
        row = await credits.grant(
            session,
            OrgContext(org_id=org_id, actor_type="platform", actor_id=None),
            credits=body.credits,
            source=body.source,
            key=f"operator:{body.key}",
            expires_at=body.expires_at,
            by=admin.email,
            note=body.note,
        )
        return CreditGrantOut.model_validate(row, from_attributes=True)
