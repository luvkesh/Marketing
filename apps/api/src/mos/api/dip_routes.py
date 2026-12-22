"""Drops in a brand's key numbers and suggested fixes (owner's video note 10, ``dips@1``):
the numbers that fell, and one drop opened with where it fell, data checks and fixes.
Read-only: nothing is stored."""

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.measurement.anomalies import shown_low
from mos.measurement.values import MetricValue
from mos.reports import dips
from mos.reports import overview as results_overview

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["measurement"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]

Realm = Literal["live", "demo", "test"]
Movement = Literal["up", "down", "flat", "unknown"]
Days = Annotated[int, Query(description="Full days in each period: 7, 30 or 90.")]
LastDay = Annotated[
    date | None, Query(description="Last day, included; yesterday in the brand's zone.")
]
Channel = Annotated[str | None, Query(min_length=1, max_length=40, pattern=r"^[a-z0-9_.:-]+$")]


class DropOut(BaseModel):
    kpi: str
    version: int
    name: str
    category: str
    direction: Literal["higher_is_better", "lower_is_better"]
    targeted: bool = Field(description="An active objective of the brand targets this KPI.")
    severity: Literal["big", "drop"] = Field(
        description=f"big: worse by {dips.BIG_PERCENT}% or more; drop: by {dips.DROP_PERCENT}%."
    )
    now: MetricValue
    before: MetricValue
    change: MetricValue = Field(description="Percent change, calculated.")
    movement: Movement


class UnusualOut(BaseModel):
    anomaly_id: UUID
    kpi: str
    version: int
    name: str
    channel: str
    day: date
    value: str
    expected_low: str
    expected_high: str
    unit: str
    currency: str | None
    direction: Literal["up", "down"]
    data_realm: str
    method: str


class DropsOut(BaseModel):
    method: str
    days: int
    first_day: date
    last_day: date
    before_first_day: date
    before_last_day: date
    time_zone: str
    realm: Realm
    drops: list[DropOut]
    unusual_days: list[UnusualOut] = Field(
        description="New unusual days in the period that went the KPI's worse way."
    )
    evidence: Literal["observational"] = "observational"


class ChannelOut(BaseModel):
    channel: str
    now: MetricValue
    before: MetricValue
    change: MetricValue
    movement: Movement
    better: bool | None


class LateSourceOut(BaseModel):
    name: str
    channel: str | None
    freshness: Literal["stale", "never_synced"]
    last_synced_at: datetime | None


class FixOut(BaseModel):
    key: str
    title: str
    why: str
    page: str = Field(description="The brand page to do it on, relative to the brand's home.")


class DiagnosisOut(BaseModel):
    method: str
    kpi: str
    version: int
    name: str
    category: str
    unit: str
    direction: Literal["higher_is_better", "lower_is_better"]
    days: int
    first_day: date
    last_day: date
    before_first_day: date
    before_last_day: date
    time_zone: str
    realm: Realm
    channel: str | None = Field(description="Set when one channel was asked for.")
    now: MetricValue
    before: MetricValue
    change: MetricValue
    movement: Movement
    better: bool | None
    severity: Literal["big", "drop"] | None = Field(description="None: it did not drop.")
    days_with_data: int
    days_with_data_before: int
    channels: list[ChannelOut] = Field(description="The same number per channel, worst first.")
    worst_channel: str | None
    late_sources: list[LateSourceOut]
    unusual_days: list[UnusualOut]
    fixes: list[FixOut]
    notes: list[str]
    evidence: Literal["observational"] = "observational"


def _shown(value: Decimal, decimals: int) -> str:
    """As the KPI shows its values: its own decimals, no padding."""
    step = Decimal(1).scaleb(-decimals)
    return format(value.quantize(step, ROUND_HALF_EVEN).normalize(), "f")


def _unusual(u: dips.Unusual) -> UnusualOut:
    a = u.anomaly
    places = u.kpi.decimals
    return UnusualOut(
        anomaly_id=a.id,
        kpi=a.kpi_key,
        version=a.kpi_version,
        name=u.kpi.name,
        channel=a.channel,
        day=a.day,
        value=_shown(a.value, places),
        expected_low=_shown(shown_low(u.kpi, a.expected_low), places),
        expected_high=_shown(a.expected_high, places),
        unit=a.unit,
        currency=a.currency,
        direction="up" if a.direction == "up" else "down",
        data_realm=a.data_realm,
        method=a.method,
    )


def _days(days: int) -> None:
    if days not in results_overview.WINDOWS:
        raise ProblemError(422, "invalid_period", "days is 7, 30 or 90")


@router.get("/measurement/drops", response_model=DropsOut)
async def list_drops(
    s: Read, maker: Maker, days: Days = 30, realm: Realm = "live", last_day: LastDay = None
) -> DropsOut:
    """The key numbers (as on the results overview) that moved their worse way by at least
    ten percent against the period before, goals first, then the worst; and the new
    unusual days in the period that went the worse way."""
    _days(days)
    async with tenant_session(s.ctx, maker) as session:
        found = await dips.drops(
            session, s.brand_id, days=days, now=datetime.now(UTC), realm=realm, last_day=last_day
        )
    p = found.periods
    return DropsOut(
        method=dips.METHOD,
        days=p.days,
        first_day=p.first,
        last_day=p.last,
        before_first_day=p.before_first,
        before_last_day=p.before_last,
        time_zone=found.time_zone,
        realm=realm,
        drops=[
            DropOut(
                kpi=d.kpi.key,
                version=d.kpi.version,
                name=d.kpi.name,
                category=d.kpi.category,
                direction=d.kpi.direction,
                targeted=d.targeted,
                severity=d.severity,
                now=d.now,
                before=d.before,
                change=d.change.value,
                movement=d.change.movement,
            )
            for d in found.drops
        ],
        unusual_days=[_unusual(u) for u in found.unusual],
    )


@router.get("/measurement/drops/{kpi}", response_model=DiagnosisOut)
async def diagnose_drop(
    kpi: Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")],
    s: Read,
    maker: Maker,
    days: Days = 30,
    realm: Realm = "live",
    channel: Channel = None,
    last_day: LastDay = None,
) -> DiagnosisOut:
    """One number opened: now and before, the same number per channel (worst first), data
    checks (fewer days with readings, late sources), its unusual days, and suggested fixes,
    each a page where a person does the work. Fixes are places to start, not a cause."""
    _days(days)
    async with tenant_session(s.ctx, maker) as session:
        d = await dips.diagnose(
            session,
            s.brand_id,
            kpi_key=kpi,
            days=days,
            now=datetime.now(UTC),
            realm=realm,
            channel=channel,
            last_day=last_day,
        )
    p = d.periods
    return DiagnosisOut(
        method=dips.METHOD,
        kpi=d.kpi.key,
        version=d.kpi.version,
        name=d.kpi.name,
        category=d.kpi.category,
        unit=d.kpi.unit,
        direction=d.kpi.direction,
        days=p.days,
        first_day=p.first,
        last_day=p.last,
        before_first_day=p.before_first,
        before_last_day=p.before_last,
        time_zone=d.time_zone,
        realm=realm,
        channel=d.channel,
        now=d.now,
        before=d.before,
        change=d.change.value,
        movement=d.change.movement,
        better=d.change.better,
        severity=d.severity,
        days_with_data=d.days_with_data,
        days_with_data_before=d.days_with_data_before,
        channels=[
            ChannelOut(
                channel=m.channel,
                now=m.now,
                before=m.before,
                change=m.change.value,
                movement=m.change.movement,
                better=m.change.better,
            )
            for m in d.channels
        ],
        worst_channel=d.worst_channel,
        late_sources=[
            LateSourceOut(
                name=x.name,
                channel=x.channel,
                freshness="stale" if x.freshness == "stale" else "never_synced",
                last_synced_at=x.last_synced_at,
            )
            for x in d.late_sources
        ],
        unusual_days=[_unusual(u) for u in d.unusual],
        fixes=[FixOut(key=f.key, title=f.title, why=f.why, page=f.page) for f in d.fixes],
        notes=d.notes,
    )
