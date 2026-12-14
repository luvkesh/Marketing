"""Platform admin API (backlog 1.7.1): the operator lists organizations and suspends or
resumes them. Separate from the product API: admin-audience tokens only, allow-listed
subjects, a recent second factor, and the ``mos_platform`` database role."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mos.api.deps import CurrentAdmin, PlatformMaker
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
