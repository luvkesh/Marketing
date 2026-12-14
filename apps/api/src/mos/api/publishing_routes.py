"""Publishing capabilities (backlog 5.1.1, 5.1.2): how each calendar placement is published,
and how each of a brand's accounts publishes each format of its channel. Reading needs
``org.read`` or ``brand.read``."""

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope, require
from mos.connectors import registry
from mos.connectors.sdk import Publishing
from mos.core.db import OrgContext, tenant_session
from mos.publishing import capabilities

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["publishing"])
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Mode = Literal["api", "assisted"]


class PublishFormatOut(BaseModel):
    format: str
    mode: Mode
    reason: str = Field(description="Why a person posts it (assisted); empty for api.")


class PublishingOut(BaseModel):
    formats: list[PublishFormatOut]
    scopes: list[str] = Field(description="Scopes a sign-in must grant to publish by API.")
    platform_scheduling: bool = Field(
        description="The platform offers its own scheduling. Never used: posts go out on our "
        "schedule through the Action Gateway."
    )
    edits: bool
    deletes: bool
    verified_by: str
    daily_cap: int | None = Field(description="Posts per account in a moving 24 hours.")
    project_daily_cap: int | None = Field(description="Uploads per day for the API project.")
    post_cost_nanos: int | None = Field(description="USD nanos per post (pay-per-use APIs).")
    post_with_link_cost_nanos: int | None


def publishing_out(p: Publishing | None) -> PublishingOut | None:
    if p is None:
        return None
    return PublishingOut(
        formats=[
            PublishFormatOut(format=f.format, mode=f.mode, reason=f.reason) for f in p.formats
        ],
        scopes=list(p.scopes),
        platform_scheduling=p.platform_scheduling,
        edits=p.edits,
        deletes=p.deletes,
        verified_by=p.verified_by,
        daily_cap=p.daily_cap,
        project_daily_cap=p.project_daily_cap,
        post_cost_nanos=p.post_cost_nanos,
        post_with_link_cost_nanos=p.post_with_link_cost_nanos,
    )


class PlatformPublishingOut(BaseModel):
    platform: str
    version: str
    channel: str
    simulated: bool
    actions: list[str]
    publishing: PublishingOut | None
    docs: list[str]
    docs_reviewed_on: date | None


class PlacementOut(BaseModel):
    channel: str
    format: str
    platform: str | None = Field(description="None when no connector serves the channel.")
    simulated: bool
    mode: Mode
    reason: str


class AccountPublishingOut(BaseModel):
    account_id: UUID
    platform: str
    channel: str
    display_name: str
    data_realm: str
    status: str
    formats: list[PublishFormatOut]


@router.get("/publishing/platforms", response_model=list[PlatformPublishingOut])
async def list_platforms(ctx: OrgRead) -> Any:
    return [
        PlatformPublishingOut(
            platform=p.platform,
            version=p.version,
            channel=p.channel,
            simulated=p.simulated,
            actions=list(p.actions),
            publishing=publishing_out(p.publishing),
            docs=list(p.docs),
            docs_reviewed_on=p.docs_reviewed_on,
        )
        for p in (c.profile for c in registry.connectors().values())
    ]


@router.get("/publishing/placements", response_model=list[PlacementOut])
async def list_placements(ctx: OrgRead) -> Any:
    return [
        PlacementOut(
            channel=s.channel,
            format=s.format,
            platform=s.platform,
            simulated=s.simulated,
            mode=s.mode,
            reason=s.reason,
        )
        for s in capabilities.placements()
    ]


@router.get("/brands/{brand_id}/publishing/accounts", response_model=list[AccountPublishingOut])
async def list_account_modes(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        listed = await capabilities.account_modes(session, s.brand_id)
    return [
        AccountPublishingOut(
            account_id=a.account.id,
            platform=a.account.platform,
            channel=a.account.channel,
            display_name=a.account.display_name,
            data_realm=a.account.data_realm,
            status=a.account.status,
            formats=[
                PublishFormatOut(format=f.format, mode=f.mode, reason=f.reason) for f in a.formats
            ],
        )
        for a in listed
    ]
