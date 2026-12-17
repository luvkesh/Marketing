"""The sufficiency gate (backlog 8.2.1, AUTONOMY_POLICY.md §5): the organization's
thresholds, and the gate checked for a change to one paid campaign."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope, require
from mos.core.db import OrgContext, tenant_session
from mos.optimization import gates
from mos.optimization.models import BOUNDS

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["optimization"])

Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Govern = Annotated[OrgContext, Depends(require("governance.manage"))]
# The same as gates.CHANGES (a test keeps them equal).
Change = Literal["budget_change", "pause", "resume", "creative_swap", "audience_change"]


class ThresholdValues(BaseModel):
    min_impressions: int = Field(description="Impressions each arm needs.")
    min_conversions: int = Field(description="Conversions each arm needs.")
    min_clicks: int = Field(description="Clicks each arm needs, for a traffic objective.")
    cooling_off_hours: int = Field(
        description="No change to the same thing within this many hours, unless a pause."
    )


class ThresholdsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_impressions: int = Field(ge=0, le=BOUNDS["min_impressions"][1])
    min_conversions: int = Field(ge=0, le=BOUNDS["min_conversions"][1])
    min_clicks: int = Field(ge=0, le=BOUNDS["min_clicks"][1])
    cooling_off_hours: int = Field(ge=0, le=BOUNDS["cooling_off_hours"][1])


class ThresholdsOut(BaseModel):
    thresholds: ThresholdValues = Field(description="What the gate uses for the organization.")
    platform_minimums: ThresholdValues = Field(description="Nothing may be set below these.")
    platform_maximums: ThresholdValues
    default: bool = Field(description="True: the organization uses the platform minimums.")
    updated_at: datetime | None
    updated_by: UUID | None


class RequirementOut(BaseModel):
    code: Literal["impressions", "conversions", "clicks", "learning_period", "cooling_off"]
    status: Literal["met", "short", "unavailable"] = Field(
        description="Unavailable: an input is missing (never counted as zero)."
    )
    have: int | None = Field(description="What there is; None when it is not known.")
    need: int | None
    unit: Literal["impressions", "conversions", "clicks", "hours"] | None
    more_needed: int | None = Field(description="How much more is needed, when short.")
    arm: str | None = Field(description="The arm a count is for (a campaign's platform id).")
    until: datetime | None = Field(description="When a learning period or cooling-off ends.")
    ref: str | None = Field(description="The earlier decision that started a cooling-off.")
    reason: str | None


class GateOut(BaseModel):
    status: Literal["passed", "insufficient_data"]
    passed: bool
    change: Change
    traffic: bool = Field(description="True: judged by clicks rather than conversions.")
    requirements: list[RequirementOut]
    missing: list[RequirementOut] = Field(description="The requirements not met.")
    thresholds: ThresholdValues
    method: str
    data_realm: str | None
    checked_at: datetime


def _thresholds_out(t: gates.Thresholds) -> ThresholdValues:
    return ThresholdValues.model_validate(t.as_json())


async def _read(ctx: OrgContext, maker: Maker) -> ThresholdsOut:
    async with tenant_session(ctx, maker) as session:
        values, row = await gates.thresholds(session)
        return ThresholdsOut(
            thresholds=_thresholds_out(values),
            platform_minimums=_thresholds_out(gates.PLATFORM_MINIMUMS),
            platform_maximums=_thresholds_out(gates.PLATFORM_MAXIMUMS),
            default=row is None,
            updated_at=None if row is None else row.updated_at,
            updated_by=None if row is None else row.updated_by,
        )


@router.get("/optimization/thresholds", response_model=ThresholdsOut)
async def get_optimization_thresholds(ctx: OrgRead, maker: Maker) -> ThresholdsOut:
    """The sufficiency thresholds every optimization step's gate uses."""
    return await _read(ctx, maker)


@router.put("/optimization/thresholds", response_model=ThresholdsOut)
async def set_optimization_thresholds(
    body: ThresholdsIn, ctx: Govern, maker: Maker
) -> ThresholdsOut:
    """Set the organization's thresholds. 422 ``below_platform_minimum`` or
    ``above_platform_maximum`` names the field and its bound; 403 ``people_only``."""
    async with tenant_session(ctx, maker) as session:
        await gates.set_thresholds(session, ctx, gates.Thresholds(**body.model_dump()))
    return await _read(ctx, maker)


@router.get(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/optimization-gate", response_model=GateOut
)
async def check_ad_campaign_gate(
    campaign_id: UUID,
    s: Read,
    maker: Maker,
    change: Annotated[Change, Query(description="The change being considered.")] = (
        "budget_change"
    ),
) -> GateOut:
    """Whether there is enough data for the change: passed, or ``insufficient_data`` with
    each requirement not met, what it has and what it needs."""
    async with tenant_session(s.ctx, maker) as session:
        r = await gates.check_campaign(session, s.brand_id, campaign_id, change)
        return GateOut(
            status=r.status,
            passed=r.passed,
            change=change,
            traffic=r.traffic,
            requirements=[RequirementOut.model_validate(q.as_json()) for q in r.requirements],
            missing=[RequirementOut.model_validate(q.as_json()) for q in r.missing],
            thresholds=_thresholds_out(r.thresholds),
            method=r.method,
            data_realm=r.data_realm,
            checked_at=r.checked_at,
        )
