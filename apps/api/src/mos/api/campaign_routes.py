"""The campaign tree (backlog 3.4.1). Reading needs ``knowledge.read``; creating, editing and
moving a campaign need ``planning.write``. The rules (tree, dates, links, status moves) are
in ``mos.planning.campaigns``."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.planning import campaigns as svc
from mos.planning.models import Campaign
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["campaigns"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Status = Literal["planned", "active", "on_hold", "completed", "cancelled"]
CampaignType = Literal[
    "always_on", "launch", "seasonal", "promotion", "brand_building", "performance", "other"
]
KpiKey = Annotated[str, Field(min_length=1, max_length=60)]


class CampaignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    campaign_type: CampaignType
    description: str | None = Field(default=None, max_length=5000)
    start_date: date
    end_date: date | None = Field(default=None, description="Included; none = open-ended.")
    parent_id: UUID | None = Field(
        default=None, description=f"Up to {svc.MAX_DEPTH} levels; inside the parent's dates."
    )
    objective_ids: list[UUID] = Field(default_factory=list, max_length=svc.MAX_OBJECTIVES)
    kpi_keys: list[KpiKey] = Field(
        default_factory=list, max_length=svc.MAX_KPIS, description="Keys of the KPI registry."
    )
    strategy_id: UUID | None = Field(default=None, description="An approved strategy version.")


class CampaignPatch(BaseModel):
    """Only the fields sent change. ``null`` clears the description, end date, parent or
    strategy."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    campaign_type: CampaignType | None = None
    description: str | None = Field(default=None, max_length=5000)
    start_date: date | None = None
    end_date: date | None = None
    parent_id: UUID | None = None
    objective_ids: list[UUID] | None = Field(default=None, max_length=svc.MAX_OBJECTIVES)
    kpi_keys: list[KpiKey] | None = Field(default=None, max_length=svc.MAX_KPIS)
    strategy_id: UUID | None = None


class CampaignMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "on_hold", "completed", "cancelled"]
    reason: str | None = Field(
        default=None, min_length=3, max_length=500, description="Required to hold or cancel."
    )


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    parent_id: UUID | None
    depth: int = Field(default=0, description="In the list: 0 = top level.")
    name: str
    campaign_type: CampaignType
    description: str | None
    start_date: date
    end_date: date | None
    status: Status
    status_reason: str | None
    objective_ids: list[UUID]
    kpi_keys: list[str]
    strategy_id: UUID | None
    data_realm: str
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    updated_at: datetime


REQUIRED = ("name", "campaign_type", "start_date", "objective_ids", "kpi_keys")


@router.get("/campaigns", response_model=list[CampaignOut])
async def list_campaigns(
    s: Read,
    maker: Maker,
    status: Annotated[list[Status] | None, Query()] = None,
) -> list[CampaignOut]:
    """Tree order: each campaign, then its sub-campaigns, by start date."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.tree(session, s.brand_id, status)
        return [
            CampaignOut.model_validate(c).model_copy(update={"depth": depth}) for c, depth in rows
        ]


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
async def create_campaign(body: CampaignIn, s: Write, maker: Maker) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        campaign = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            svc.Fields(
                name=body.name,
                campaign_type=body.campaign_type,
                description=body.description,
                start_date=body.start_date,
                end_date=body.end_date,
                parent_id=body.parent_id,
                objective_ids=body.objective_ids,
                kpi_keys=body.kpi_keys,
                strategy_id=body.strategy_id,
            ),
        )
        await session.refresh(campaign)
        return campaign


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: UUID, s: Read, maker: Maker) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.get(session, s.brand_id, campaign_id)


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
async def edit_campaign(campaign_id: UUID, body: CampaignPatch, s: Write, maker: Maker) -> Campaign:
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    cleared = [k for k in REQUIRED if k in changes and changes[k] is None]
    if cleared:
        raise ProblemError(422, "validation_failed", "these fields cannot be null", cleared)
    async with tenant_session(s.ctx, maker) as session:
        campaign = await svc.update(session, s.ctx, s.brand_id, campaign_id, changes)
        await session.refresh(campaign)
        return campaign


@router.post("/campaigns/{campaign_id}/status", response_model=CampaignOut)
async def move_campaign(
    campaign_id: UUID, body: CampaignMoveIn, s: Write, maker: Maker
) -> Campaign:
    async with tenant_session(s.ctx, maker) as session:
        campaign = await svc.move(
            session, s.ctx, s.brand_id, campaign_id, target=body.status, reason=body.reason
        )
        await session.refresh(campaign)
        return campaign
