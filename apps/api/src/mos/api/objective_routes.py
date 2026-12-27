"""Objectives, KPI targets and weights (backlog E1.6)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api import crud
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.money import CurrencyCode
from mos.core.names import VisibleName
from mos.core.timezones import known_zone
from mos.measurement.registry import registry
from mos.objectives import service as svc
from mos.objectives.models import CATEGORIES, BusinessObjective
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["objectives"])
Read = Annotated[BrandScope, Depends(brand_scope("company.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("objectives.write"))]

Category = Literal[CATEGORIES]  # type: ignore[valid-type]


class Constraint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["budget", "brand", "legal", "channel", "market", "inventory", "timing", "other"]
    description: str = Field(min_length=3, max_length=1000)


# How far from today a goal's dates may reach, either way.
GOAL_YEARS = 10


class ObjectiveIn(BaseModel):
    name: VisibleName = Field(min_length=1, max_length=200)
    category: Category
    # As long as the form allows: the goal goes into agent context.
    description: str | None = Field(default=None, max_length=2000)
    priority: int = Field(ge=1, le=5)
    timeframe_start: date
    timeframe_end: date
    constraints: list[Constraint] = []
    status: Literal["active", "paused", "achieved", "archived"] = "active"
    expected_updated_at: datetime | None = Field(
        default=None,
        description=(
            "On a change: the goal's updated_at as it was loaded. When the goal was saved "
            "since, the change is refused with 409 version_conflict."
        ),
    )

    def check_timeframe(self, today: date | None = None) -> None:
        """The goal's period: it ends after it starts (422 ``invalid_period``, which has a
        plain message for people) and lies within ten years of today either way (422
        ``period_out_of_range``), so a typo such as the year 1 or 9999 is caught."""
        if self.timeframe_end <= self.timeframe_start:
            raise ProblemError(422, "invalid_period", "the end date must come after the start date")
        now = today or datetime.now(UTC).date()
        if self.timeframe_start.year < now.year - GOAL_YEARS or (
            self.timeframe_end.year > now.year + GOAL_YEARS
        ):
            raise ProblemError(
                422,
                "period_out_of_range",
                f"a goal's dates must be within {GOAL_YEARS} years of today",
            )

    def to_fields(self) -> dict[str, Any]:
        """Column values: dates stay dates, constraints become plain JSON."""
        fields = self.model_dump(exclude={"constraints", "expected_updated_at"})
        fields["constraints"] = [c.model_dump() for c in self.constraints]
        return fields


# The columns are NUMERIC(20, 6): a larger value (1e30) was a server error when stored.
Amount = Annotated[Decimal, Field(max_digits=20, decimal_places=6, allow_inf_nan=False)]


class TargetIn(BaseModel):
    kpi_key: str = Field(min_length=1, max_length=100)
    is_primary: bool = False
    baseline_value: Amount | None = None
    baseline_period_start: date | None = None
    baseline_period_end: date | None = None
    baseline_unavailable_reason: str | None = Field(default=None, max_length=300)
    target_value: Amount
    floor_value: Amount | None = None
    currency: CurrencyCode | None = None


class TargetOut(TargetIn):
    model_config = ConfigDict(from_attributes=True)
    # What is stored is shown as it is, even a code saved before codes were checked.
    currency: str | None = None
    id: UUID
    kpi_version: int


class ObjectiveOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    category: str
    description: str | None
    priority: int
    timeframe_start: date
    timeframe_end: date
    constraints: list[dict[str, Any]]
    status: str
    updated_at: datetime
    targets: list[TargetOut] = []
    missing: list[str] = []


class WeightsIn(BaseModel):
    raw_weights: dict[UUID, int]


class WeightItem(BaseModel):
    objective_id: UUID
    objective_name: str
    raw_weight: int
    normalized_weight: Decimal
    display_percent: Decimal


class WeightsOut(BaseModel):
    version: int | None
    raw_total: int
    items: list[WeightItem]


class KpiOut(BaseModel):
    key: str
    version: int
    name: str
    category: str
    unit: str
    direction: str
    formula: str
    inputs: dict[str, str] = Field(description="Input metric keys and their units.")
    classification: str
    decimals: int
    notes: str | None


def _out(obj: BusinessObjective, targets: list[Any]) -> ObjectiveOut:
    out = ObjectiveOut.model_validate(obj)
    out.targets = [TargetOut.model_validate(t) for t in targets]
    out.missing = svc.completeness(obj, targets)
    return out


@router.get("/kpis", response_model=list[KpiOut])
async def list_kpis(s: Read) -> list[KpiOut]:
    return [
        KpiOut(
            key=k.key,
            version=k.version,
            name=k.name,
            category=k.category,
            unit=k.unit,
            direction=k.direction,
            formula=k.formula,
            inputs=dict(k.inputs),
            classification=k.classification,
            decimals=k.decimals,
            notes=k.notes,
        )
        for k in registry().latest()
    ]


@router.get("/objectives", response_model=list[ObjectiveOut])
async def list_objectives(s: Read, maker: Maker) -> list[ObjectiveOut]:
    async with tenant_session(s.ctx, maker) as session:
        objs = list(
            (
                await session.scalars(
                    select(BusinessObjective)
                    .where(BusinessObjective.brand_id == s.brand_id)
                    .order_by(BusinessObjective.priority, BusinessObjective.name)
                )
            ).all()
        )
        targets = await svc.targets_for(session, [o.id for o in objs])
    return [_out(o, targets[o.id]) for o in objs]


async def _today(session: AsyncSession, brand_id: UUID) -> date:
    """Today in the business's time zone, the day the goal form counts years from."""
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return datetime.now(UTC).astimezone(known_zone(brand.timezone)).date()


@router.post("/objectives", response_model=ObjectiveOut, status_code=201)
async def create_objective(body: ObjectiveIn, s: Write, maker: Maker) -> ObjectiveOut:
    async with tenant_session(s.ctx, maker) as session:
        body.check_timeframe(await _today(session, s.brand_id))
        obj = await crud.create_row(session, s.ctx, BusinessObjective, s.brand_id, body.to_fields())
        await session.refresh(obj, ["updated_at"])
    return _out(obj, [])


@router.put("/objectives/{objective_id}", response_model=ObjectiveOut)
async def put_objective(
    objective_id: UUID, body: ObjectiveIn, s: Write, maker: Maker
) -> ObjectiveOut:
    async with tenant_session(s.ctx, maker) as session:
        body.check_timeframe(await _today(session, s.brand_id))
        obj = await crud.update_row(
            session,
            s.ctx,
            BusinessObjective,
            s.brand_id,
            objective_id,
            body.to_fields(),
            expected_updated_at=body.expected_updated_at,
            what="goal",
        )
        targets = (await svc.targets_for(session, [obj.id]))[obj.id]
    return _out(obj, targets)


@router.put("/objectives/{objective_id}/targets", response_model=TargetOut)
async def put_target(objective_id: UUID, body: TargetIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.upsert_target(session, s.ctx, s.brand_id, objective_id, body.model_dump())


@router.delete("/objectives/{objective_id}/targets/{kpi}", status_code=204)
async def delete_target(objective_id: UUID, kpi: str, s: Write, maker: Maker) -> None:
    """Removes the goal's target for one number (audited ``kpi_target.deleted``)."""
    async with tenant_session(s.ctx, maker) as session:
        await svc.remove_target(session, s.ctx, s.brand_id, objective_id, kpi)


@router.get("/objective-weights", response_model=WeightsOut)
async def get_weights(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.current_weights(session, s.brand_id)


@router.put("/objective-weights", response_model=WeightsOut)
async def put_weights(body: WeightsIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.set_weights(session, s.ctx, s.brand_id, body.raw_weights)
