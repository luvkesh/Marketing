"""Video ads from the brand's posts (backlog H.8.1, H.8.2, ``mos.video``). Candidates need
``analytics.read``; making a plan ``creative.write``; reading plans ``brand.read``. Nothing
is rendered or sent yet: rendering waits on the media provider (OD-16)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.video import service
from mos.video.models import VideoPlan

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["video"])
Analytics = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]


class VideoPlanOut(BaseModel):
    id: UUID
    publication_id: UUID
    adaptation_id: UUID
    method: str
    seconds: int
    plan: dict[str, Any]
    status: str
    data_realm: str
    created_by: UUID | None
    created_at: datetime


def plan_out(row: VideoPlan) -> VideoPlanOut:
    return VideoPlanOut.model_validate(row, from_attributes=True)


@router.get("/video-ads/candidates", response_model=list[service.Candidate])
async def candidates(
    s: Analytics,
    maker: Maker,
    days: Annotated[int, Query(ge=1, le=service.MAX_DAYS)] = 30,
    realm: Literal["live", "demo"] = "live",
) -> Any:
    """The brand's published posts whose images are all stored and licensed, best engagement
    rate first."""
    async with tenant_session(s.ctx, maker) as session:
        return await service.candidates(session, s.brand_id, days=days, realm=realm)


@router.post("/video-plans", response_model=VideoPlanOut, status_code=201)
async def make_plan(body: service.PlanIn, s: Write, maker: Maker) -> Any:
    """A 9:16 plan from one post. 409 ``not_published``, ``media_not_usable``; 422
    ``too_long`` (over 90 s), ``ad_length`` (6 to 30 s), ``no_images``,
    ``image_size_unknown``."""
    async with tenant_session(s.ctx, maker) as session:
        return plan_out(await service.make_plan(session, s.ctx, s.brand_id, body))


@router.get("/video-plans", response_model=list[VideoPlanOut])
async def list_plans(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [plan_out(p) for p in await service.plans(session, s.brand_id)]


@router.get("/video-plans/{plan_id}", response_model=VideoPlanOut)
async def get_plan(plan_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return plan_out(await service.get(session, s.brand_id, plan_id))
