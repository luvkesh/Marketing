"""Unusual changes in a brand's daily numbers (backlog 8.3.1): the anomalies found after
syncs, a read-only check of one day, and acknowledging or dismissing an anomaly."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.measurement import anomalies, robust_z
from mos.measurement.models import MetricAnomaly
from mos.measurement.registry import registry
from mos.measurement.values import Classification, MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["measurement"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
# Analysts own measurement; owners and admins hold it too.
Manage = Annotated[BrandScope, Depends(brand_scope("data.manage"))]

Realm = Literal["live", "demo", "test"]
Status = Literal["new", "acknowledged", "dismissed"]
Key = Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]
Channel = Annotated[str, Query(min_length=1, max_length=40, pattern=r"^[a-z0-9_.:-]+$")]
OBSERVATIONAL = "Observational: we saw this change; we have not shown what caused it."
RANGE_NOTE = (
    f"{robust_z.METHOD}: the baseline median plus or minus {robust_z.THRESHOLD} scaled deviations"
)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _value(
    kpi: str,
    version: int,
    value: Decimal,
    unit: str,
    currency: str | None,
    classification: Classification,
    day: date,
    realm: str,
    notes: list[str] | None = None,
) -> MetricValue:
    return MetricValue(
        kpi=kpi,
        version=version,
        status="ok",
        value=_plain(value),
        unit=unit,
        currency=currency,
        classification=classification,
        notes=notes or [],
        period=(day, day),
        data_realm=realm,
    )


def _summary(
    kpi_key: str,
    version: int,
    channel: str,
    day: date,
    value: str,
    low: str,
    high: str,
    direction: str,
) -> str:
    definition = registry().get(kpi_key, version)
    name = definition.name if definition else kpi_key
    side = "above" if direction == "up" else "below"
    return f"{name} on {channel} was {value} on {day}, {side} the usual {low} to {high}."


class AnomalyOut(BaseModel):
    id: UUID
    brand_id: UUID
    channel: str
    kpi: str
    kpi_version: int
    day: date
    value: MetricValue
    expected_low: MetricValue = Field(description="Classified estimated.")
    expected_high: MetricValue = Field(description="Classified estimated.")
    score: str = Field(description="Robust z-score, a decimal string.")
    direction: Literal["up", "down"]
    method: str
    baseline: dict[str, object] = Field(
        description="mode (weekday or trailing), days, values, median, spread, threshold."
    )
    evidence: Literal["observational"] = "observational"
    summary: str
    data_realm: str
    sync_run_id: UUID | None
    status: Status
    acted_by: UUID | None
    acted_at: datetime | None
    note: str | None
    detected_at: datetime


def _out(r: MetricAnomaly) -> AnomalyOut:
    cls: Classification = r.classification  # type: ignore[assignment]
    common = (r.kpi_key, r.kpi_version)
    low = _value(
        *common,
        anomalies.shown_low(registry().get(r.kpi_key, r.kpi_version), r.expected_low),
        r.unit,
        r.currency,
        "estimated",
        r.day,
        r.data_realm,
        [RANGE_NOTE],
    )
    high = _value(
        *common, r.expected_high, r.unit, r.currency, "estimated", r.day, r.data_realm, [RANGE_NOTE]
    )
    value = _value(*common, r.value, r.unit, r.currency, cls, r.day, r.data_realm, [OBSERVATIONAL])
    return AnomalyOut(
        id=r.id,
        brand_id=r.brand_id,
        channel=r.channel,
        kpi=r.kpi_key,
        kpi_version=r.kpi_version,
        day=r.day,
        value=value,
        expected_low=low,
        expected_high=high,
        score=_plain(r.score),
        direction="up" if r.direction == "up" else "down",
        method=r.method,
        baseline=dict(r.baseline),
        summary=_summary(
            *common,
            r.channel,
            r.day,
            value.value or "",
            low.value or "",
            high.value or "",
            r.direction,
        ),
        data_realm=r.data_realm,
        sync_run_id=r.sync_run_id,
        status=r.status,
        acted_by=r.acted_by,
        acted_at=r.acted_at,
        note=r.note,
        detected_at=r.detected_at,
    )


class CheckOut(BaseModel):
    kpi: str
    kpi_version: int
    channel: str
    day: date
    data_realm: str
    method: str
    status: Literal["ok", "unavailable"]
    reason: str | None = Field(description="Why no score exists (thin history, no value).")
    value: MetricValue | None
    expected_low: MetricValue | None
    expected_high: MetricValue | None
    score: str | None
    baseline_mode: Literal["weekday", "trailing"] | None
    baseline_days: int
    anomaly: bool
    direction: Literal["up", "down"] | None
    evidence: Literal["observational"] = "observational"


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, min_length=3, max_length=500)


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=3, max_length=500, description="Why it needs no attention.")


@router.get("/anomalies", response_model=list[AnomalyOut])
async def list_anomalies(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query()] = None,
    realm: Annotated[Realm | None, Query()] = None,
    kpi: Key | None = None,
    channel: Channel | None = None,
    limit: Annotated[int, Query(ge=1, le=anomalies.MAX_LIST)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AnomalyOut]:
    """Newest day first. Demo anomalies carry ``data_realm='demo'``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await anomalies.listed(
            session,
            s.brand_id,
            status=status,
            realm=realm,
            kpi_key=kpi,
            channel=channel,
            limit=limit,
            offset=offset,
        )
        return [_out(r) for r in rows]


@router.get("/anomalies/check", response_model=CheckOut)
async def check_anomaly(
    s: Read,
    maker: Maker,
    kpi: Key,
    channel: Channel,
    day: Annotated[date, Query()],
    realm: Annotated[Realm, Query()] = "live",
) -> CheckOut:
    """Score one day of one series without storing anything; ``unavailable`` with the
    reason when the day has no value or the history is too thin."""
    definition = registry().get(kpi)
    if definition is None:
        raise ProblemError(422, "unknown_kpi", f"unknown KPI {kpi!r}")
    async with tenant_session(s.ctx, maker) as session:
        [found] = await anomalies.check_days(
            session, s.brand_id, kpi=definition, channel=channel, days=[day], realm=realm
        )
    c = found.check
    point = found.point
    common = (definition.key, definition.version)
    currency = point.value.currency if point else None
    value = None
    if c.value is not None and point is not None:
        value = _value(
            *common, c.value, definition.unit, currency, point.value.classification, day, realm
        )
    bounds = [
        None
        if b is None
        else _value(*common, b, definition.unit, currency, "estimated", day, realm, [RANGE_NOTE])
        for b in (c.expected_low, c.expected_high)
    ]
    return CheckOut(
        kpi=definition.key,
        kpi_version=definition.version,
        channel=channel,
        day=day,
        data_realm=realm,
        method=robust_z.METHOD,
        status=c.status,
        reason=c.reason,
        value=value,
        expected_low=bounds[0],
        expected_high=bounds[1],
        score=None if c.score is None else _plain(c.score),
        baseline_mode=c.baseline.mode if c.baseline else None,
        baseline_days=len(c.baseline.days) if c.baseline else 0,
        anomaly=c.anomaly,
        direction=c.direction,
    )


@router.post("/anomalies/{anomaly_id}/acknowledge", response_model=AnomalyOut)
async def acknowledge_anomaly(
    anomaly_id: UUID, body: DecisionIn, s: Manage, maker: Maker
) -> AnomalyOut:
    """A person saw it and it is real. 403 ``people_only``; 409 ``already_acknowledged``,
    ``already_dismissed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await anomalies.decide(
            session, s.ctx, s.brand_id, anomaly_id, "acknowledged", body.note
        )
        return _out(row)


@router.post("/anomalies/{anomaly_id}/dismiss", response_model=AnomalyOut)
async def dismiss_anomaly(anomaly_id: UUID, body: DismissIn, s: Manage, maker: Maker) -> AnomalyOut:
    """A person saw it and it needs no attention, with why. Same errors as acknowledge."""
    async with tenant_session(s.ctx, maker) as session:
        row = await anomalies.decide(session, s.ctx, s.brand_id, anomaly_id, "dismissed", body.note)
        return _out(row)
