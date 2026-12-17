"""Creative fatigue (backlog 8.3.2): the posts people are tiring of, found after syncs, a
read-only check of one post, and acknowledging or dismissing a note."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.measurement import fatigue
from mos.measurement.models import CreativeFatigue
from mos.measurement.registry import registry
from mos.measurement.values import Classification, MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["measurement"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("data.manage"))]

Realm = Literal["live", "demo", "test"]
Status = Literal["new", "acknowledged", "dismissed"]
RateKpi = Literal["ctr", "er_impressions"]
FIT_NOTE = f"{fatigue.METHOD}: Theil-Sen fitted value over the days judged"
OBSERVATIONAL = (
    "Observational: we saw these move together; we have not proven one caused the other."
)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _value(
    kpi: str,
    version: int,
    unit: str,
    value: Decimal,
    first: date,
    last: date,
    realm: str,
    classification: Classification = "estimated",
) -> MetricValue:
    return MetricValue(
        kpi=kpi,
        version=version,
        status="ok",
        value=_plain(value),
        unit=unit,
        classification=classification,
        notes=[FIT_NOTE, OBSERVATIONAL],
        period=(first, last),
        data_realm=realm,
    )


class FatigueOut(BaseModel):
    id: UUID
    brand_id: UUID
    data_source_id: UUID
    channel: str | None
    entity_type: str
    entity_id: str
    kpi: str
    kpi_version: int
    first_day: date
    last_day: date
    days_used: int
    rate_start: MetricValue = Field(description="Fitted rate on the first day judged.")
    rate_end: MetricValue = Field(description="Fitted rate on the last day judged.")
    frequency_start: MetricValue = Field(description="Impressions per person reached, first day.")
    frequency_end: MetricValue
    rate_slope: str = Field(description="Theil-Sen slope per day, a decimal string.")
    rate_p_value: str = Field(description="Mann-Kendall two-sided p-value.")
    frequency_slope: str
    frequency_p_value: str
    method: str
    series: dict[str, object] = Field(
        description="days, daily rates, frequencies, observation ids, S statistics."
    )
    summary: str
    evidence: Literal["observational"] = "observational"
    data_realm: str
    sync_run_id: UUID | None
    status: Status
    acted_by: UUID | None
    acted_at: datetime | None
    note: str | None
    detected_at: datetime


def _frequency(r: CreativeFatigue, value: Decimal, day: date) -> MetricValue:
    """Lifetime impressions over lifetime reach on that day, as computed."""
    out = _value("frequency", 1, "ratio", value, day, day, r.data_realm, "calculated")
    out.notes = [f"{fatigue.METHOD}: lifetime impressions / lifetime reach", OBSERVATIONAL]
    return out


def _out(r: CreativeFatigue) -> FatigueOut:
    definition = registry().get(r.kpi_key, r.kpi_version)
    unit = definition.unit if definition else "percent"
    span = (r.kpi_key, r.kpi_version, unit)
    return FatigueOut(
        id=r.id,
        brand_id=r.brand_id,
        data_source_id=r.data_source_id,
        channel=r.channel,
        entity_type=r.entity_type,
        entity_id=r.entity_id,
        kpi=r.kpi_key,
        kpi_version=r.kpi_version,
        first_day=r.first_day,
        last_day=r.last_day,
        days_used=r.days_used,
        rate_start=_value(*span, r.rate_start, r.first_day, r.last_day, r.data_realm),
        rate_end=_value(*span, r.rate_end, r.first_day, r.last_day, r.data_realm),
        frequency_start=_frequency(r, r.frequency_start, r.first_day),
        frequency_end=_frequency(r, r.frequency_end, r.last_day),
        rate_slope=_plain(r.rate_slope),
        rate_p_value=_plain(r.rate_p_value),
        frequency_slope=_plain(r.frequency_slope),
        frequency_p_value=_plain(r.frequency_p_value),
        method=r.method,
        series=dict(r.series),
        summary=r.summary,
        data_realm=r.data_realm,
        sync_run_id=r.sync_run_id,
        status=r.status,
        acted_by=r.acted_by,
        acted_at=r.acted_at,
        note=r.note,
        detected_at=r.detected_at,
    )


class CheckDay(BaseModel):
    day: date
    rate: str
    frequency: str


class CheckOut(BaseModel):
    data_source_id: UUID
    entity_type: str
    entity_id: str
    kpi: str
    kpi_version: int
    method: str
    data_realm: str
    status: Literal["ok", "unavailable"]
    reason: str | None = Field(description="Why it cannot be judged (thin history, no reach).")
    days: list[CheckDay]
    fatigued: bool
    rate_p_value: str | None
    frequency_p_value: str | None
    rate_slope: str | None
    frequency_slope: str | None
    summary: str | None
    evidence: Literal["observational"] = "observational"


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, min_length=3, max_length=500)


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=3, max_length=500, description="Why it needs no attention.")


@router.get("/fatigue", response_model=list[FatigueOut])
async def list_fatigue(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query()] = None,
    realm: Annotated[Realm | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=fatigue.MAX_LIST)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FatigueOut]:
    """Newest last day first. Demo notes carry ``data_realm='demo'``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await fatigue.listed(
            session, s.brand_id, status=status, realm=realm, limit=limit, offset=offset
        )
        return [_out(r) for r in rows]


@router.get("/fatigue/check", response_model=CheckOut)
async def check_fatigue(
    s: Read,
    maker: Maker,
    data_source_id: Annotated[UUID, Query()],
    entity_id: Annotated[str, Query(min_length=1, max_length=200)],
    kpi: Annotated[RateKpi, Query()] = "ctr",
    entity_type: Annotated[str, Query(min_length=1, max_length=40)] = "post",
) -> CheckOut:
    """Judge one post without storing anything; ``unavailable`` with the reason when it
    cannot be judged."""
    async with tenant_session(s.ctx, maker) as session:
        source = await fatigue.source_of(session, s.brand_id, data_source_id)
        j = await fatigue.check(session, source, entity_type, entity_id, kpi)
        realm = source.data_realm
    return CheckOut(
        data_source_id=data_source_id,
        entity_type=entity_type,
        entity_id=entity_id,
        kpi=j.kpi.key,
        kpi_version=j.kpi.version,
        method=fatigue.METHOD,
        data_realm=realm,
        status=j.status,
        reason=j.reason,
        days=[
            CheckDay(day=d.day, rate=_plain(d.rate), frequency=_plain(d.frequency)) for d in j.days
        ],
        fatigued=j.fatigued,
        rate_p_value=_plain(j.rate_trend.p_value) if j.rate_trend else None,
        frequency_p_value=_plain(j.frequency_trend.p_value) if j.frequency_trend else None,
        rate_slope=_plain(j.rate_fit.slope) if j.rate_fit else None,
        frequency_slope=_plain(j.frequency_fit.slope) if j.frequency_fit else None,
        summary=fatigue.summary(j) if j.fatigued else None,
    )


@router.post("/fatigue/{fatigue_id}/acknowledge", response_model=FatigueOut)
async def acknowledge_fatigue(
    fatigue_id: UUID, body: DecisionIn, s: Manage, maker: Maker
) -> FatigueOut:
    """A person saw it and it is real. 403 ``people_only``; 409 ``already_acknowledged``,
    ``already_dismissed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fatigue.decide(
            session, s.ctx, s.brand_id, fatigue_id, "acknowledged", body.note
        )
        return _out(row)


@router.post("/fatigue/{fatigue_id}/dismiss", response_model=FatigueOut)
async def dismiss_fatigue(fatigue_id: UUID, body: DismissIn, s: Manage, maker: Maker) -> FatigueOut:
    """A person saw it and it needs no attention, with why. Same errors as acknowledge."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fatigue.decide(session, s.ctx, s.brand_id, fatigue_id, "dismissed", body.note)
        return _out(row)
