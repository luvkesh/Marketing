"""An organization's plan and what it uses of each limit (backlog 9.2.2). Any member may
read it (``org.read``); plans are assigned by the platform operator (``/admin/v1``)."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mos.api.deps import Maker, require
from mos.billing import plans as plan_usage
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.model_gateway import quota

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["plan"])
Read = Annotated[OrgContext, Depends(require("org.read"))]


class LimitOut(BaseModel):
    limit: Literal["seats", "brands", "ai_spend_month_minor", "posts_month"]
    used: int = Field(
        description="seats: active members and open invitations; brands: active brands; "
        "ai_spend_month_minor: model and media spend this UTC month in minor units, rounded "
        "up; posts_month: live posts going out by API this UTC month."
    )
    allowed: int | None = Field(description="None: the plan sets no limit.")
    reached: bool


class PlanOut(BaseModel):
    key: str
    name: str
    since: datetime | None = Field(description="When it was assigned (None: the default plan).")
    ai_currency: str
    month_starts_at: datetime
    month_resets_at: datetime
    limits: list[LimitOut]


@router.get("/plan", response_model=PlanOut)
async def get_plan(ctx: Read, maker: Maker, request: Request) -> PlanOut:
    settings: Settings = request.app.state.settings
    defaults = quota.QuotaDefaults(
        settings.model_daily_quota_minor, settings.model_monthly_quota_minor
    )
    async with tenant_session(ctx, maker) as session:
        s = await plan_usage.status(session, ctx, defaults)
    return PlanOut(
        key=s.plan.key,
        name=s.plan.name,
        since=s.since,
        ai_currency=s.ai_currency,
        month_starts_at=s.month_starts_at,
        month_resets_at=s.month_resets_at,
        limits=[
            LimitOut(
                limit=u.limit,
                used=u.used,
                allowed=u.allowed,
                reached=u.allowed is not None and u.used >= u.allowed,
            )
            for u in s.limits
        ],
    )
