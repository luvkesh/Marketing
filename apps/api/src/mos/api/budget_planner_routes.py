"""The budget planner (backlog H.4.1, H.4.2, ``mos.budget_planner``): response curves from
the brand's own spend and reported counts, and saved "what if" scenarios. Reading needs
``analytics.read``; asking a scenario needs ``planning.write``. Nothing here changes a
budget."""

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.budget_planner import service
from mos.budget_planner.models import BudgetScenario
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["budget planner"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Plan = Annotated[BrandScope, Depends(brand_scope("planning.write"))]


class CurveOut(BaseModel):
    channel: str
    status: Literal["ok", "unavailable"]
    reason: str | None
    days: int = Field(description="Days with both spend and a reported count.")
    method: str
    quality: Literal["good", "fair", "poor"] | None = None
    r2: str | None = None
    returns: str | None = Field(
        default=None,
        description="How fast returns fall, 0 to 1: 1 means each extra rupee buys as much as "
        "the last, lower means less.",
    )
    first_day: date | None = None
    last_day: date | None = None
    min_daily_minor: int | None = None
    max_daily_minor: int | None = None
    notes: list[str] = Field(default_factory=list)


class CurvesOut(BaseModel):
    currency: str
    metric: str
    history_first: date
    history_last: date
    curves: list[CurveOut]


class ChannelPlanOut(BaseModel):
    channel: str
    baseline_minor: int
    planned_minor: int
    curve: CurveOut
    baseline_forecast: MetricValue
    planned_forecast: MetricValue


class ScenarioOut(BaseModel):
    id: UUID
    name: str
    currency: str
    metric: str
    horizon_days: int
    history_first: date
    history_last: date
    method: str
    inputs: dict[str, Any]
    channels: list[ChannelPlanOut]
    baseline_total_minor: int
    planned_total_minor: int
    baseline_total: MetricValue
    planned_total: MetricValue
    data_realm: str
    created_by: UUID | None
    created_at: Any


def scenario_out(row: BudgetScenario) -> ScenarioOut:
    r = row.result
    return ScenarioOut(
        id=row.id,
        name=row.name,
        currency=row.currency,
        metric=row.metric,
        horizon_days=row.horizon_days,
        history_first=row.history_first,
        history_last=row.history_last,
        method=row.method,
        inputs=row.inputs,
        channels=[ChannelPlanOut.model_validate(c) for c in r["channels"]],
        baseline_total_minor=r["baseline_total_minor"],
        planned_total_minor=r["planned_total_minor"],
        baseline_total=MetricValue.model_validate(r["baseline_total"]),
        planned_total=MetricValue.model_validate(r["planned_total"]),
        data_realm=row.data_realm,
        created_by=row.created_by,
        created_at=row.created_at,
    )


@router.get("/budget-planner/curves", response_model=CurvesOut)
async def get_curves(
    s: Read,
    maker: Maker,
    currency: Annotated[str, Query(pattern=r"^[A-Z]{3}$")],
    metric: Annotated[service.Metric, Query()] = "clicks",
    history_days: Annotated[int, Query(ge=service.BASELINE_DAYS, le=180)] = 56,
    realm: Annotated[Literal["live", "demo"], Query()] = "live",
) -> CurvesOut:
    """Each channel's curve from the days it spent in this currency."""
    async with tenant_session(s.ctx, maker) as session:
        first, last = await service.history_window(session, s.brand_id, history_days)
        found, _ = await service.curves_for(
            session, s.brand_id, currency, metric, first, last, realm
        )
    return CurvesOut(
        currency=currency,
        metric=metric,
        history_first=first,
        history_last=last,
        curves=[CurveOut.model_validate(service.curve_json(c)) for c in found.values()],
    )


@router.post("/budget-scenarios", response_model=ScenarioOut, status_code=201)
async def create_scenario(body: service.ScenarioIn, s: Plan, maker: Maker) -> ScenarioOut:
    """Forecast a move or a new split and save it. 422 ``not_enough_spend``."""
    async with tenant_session(s.ctx, maker) as session:
        return scenario_out(await service.create(session, s.ctx, s.brand_id, body))


@router.get("/budget-scenarios", response_model=list[ScenarioOut])
async def list_scenarios(
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ScenarioOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [scenario_out(r) for r in await service.listed(session, s.brand_id, limit, offset)]


@router.get("/budget-scenarios/{scenario_id}", response_model=ScenarioOut)
async def get_scenario(scenario_id: UUID, s: Read, maker: Maker) -> ScenarioOut:
    async with tenant_session(s.ctx, maker) as session:
        return scenario_out(await service.get(session, s.brand_id, scenario_id))
