"""Measurement: data sources, metric uploads, KPI calculations and their provenance
(backlog 2.6.1-2.6.5)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.names import VisibleName
from mos.measurement import anomalies, fatigue, service
from mos.measurement.freshness import Freshness, assess
from mos.measurement.models import DataSource, MetricObservation, SyncRun
from mos.measurement.series import Granularity
from mos.measurement.values import MetricValue
from mos.reports import overview as results_overview

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["measurement"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("data.manage"))]

Realm = Literal["live", "demo", "test"]
Grain = Literal["day", "week", "month", "quarter", "year", "lifetime"]
Key = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]
# Stored values are NUMERIC(30, 6); show them without padding ("400", not "400.000000").
Plain = Annotated[Decimal, PlainSerializer(lambda d: format(d.normalize(), "f"), return_type=str)]
Label = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_.:-]+$")]


# --- sources -------------------------------------------------------------------------------


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Connector sources (GA4, Search Console, Meta) are created when an integration is
    # connected, through the Action Gateway; only upload sources are created here.
    kind: Literal["manual", "simulated"]
    name: VisibleName = Field(min_length=1, max_length=200)
    channel: Label | None = None
    account_ref: str | None = Field(default=None, max_length=200)
    data_realm: Literal["live", "test"] | None = Field(
        default=None, description="Simulated sources are always demo; others default to live."
    )
    settlement_days: int = Field(default=0, ge=0, le=90)
    freshness_sla_hours: int | None = Field(default=None, ge=1, le=24 * 31)


class _SourceRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    name: str
    channel: str | None
    account_ref: str | None
    connector: str | None
    status: str
    data_realm: str
    settlement_days: int
    freshness_sla_hours: int | None
    created_at: datetime
    last_synced_at: datetime | None


class SourceOut(_SourceRow):
    freshness: Freshness = Field(
        description="fresh, stale (no sync within the SLA), never_synced, or no_sla."
    )
    stale_since: datetime | None = Field(description="The last sync plus the SLA, when stale.")


def source_out(source: DataSource, now: datetime) -> SourceOut:
    state = assess(source.last_synced_at, source.freshness_sla_hours, now)
    row = _SourceRow.model_validate(source).model_dump()
    return SourceOut(**row, freshness=state.status, stale_since=state.stale_since)


@router.get("/measurement/sources", response_model=list[SourceOut])
async def list_sources(s: Read, maker: Maker) -> Any:
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        rows = await session.scalars(
            select(DataSource)
            .where(DataSource.brand_id == s.brand_id)
            .order_by(DataSource.created_at)
        )
        return [source_out(row, now) for row in rows]


@router.post("/measurement/sources", response_model=SourceOut, status_code=201)
async def create_source(body: SourceIn, s: Manage, maker: Maker) -> Any:
    fields = body.model_dump()
    fields["data_realm"] = fields["data_realm"] or "live"
    async with tenant_session(s.ctx, maker) as session:
        created = await service.create_source(session, s.ctx, s.brand_id, fields)
        return source_out(created, datetime.now(UTC))


# --- uploads -------------------------------------------------------------------------------


class ObservationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric_key: Key
    channel: Label | None = Field(default=None, description="Defaults to the source's channel.")
    entity_type: Label | None = None
    entity_id: str | None = Field(default=None, max_length=200)
    period_start: date
    period_end: date
    grain: Grain
    value: Decimal | None = Field(
        default=None,
        max_digits=30,
        decimal_places=6,
        description="Money is whole minor units (paise for INR) with a currency.",
    )
    value_status: Literal["present", "missing", "withheld"] = Field(
        default="present",
        description="Missing is never zero: send missing or withheld with no value.",
    )
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    dimensions: dict[str, str] = Field(default_factory=dict, max_length=20)
    supersedes_id: UUID | None = Field(
        default=None, description="The observation this one corrects. History is kept."
    )


class SyncRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")
    window_start: date
    window_end: date
    observations: list[ObservationIn] = Field(min_length=1, max_length=service.MAX_OBSERVATIONS)


class SyncRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    data_source_id: UUID
    window_start: date
    window_end: date
    status: str
    records: int
    raw_sha256: str | None
    raw_size_bytes: int | None
    started_at: datetime
    started_by: UUID | None


class ObservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    data_source_id: UUID
    sync_run_id: UUID
    metric_key: str
    channel: str | None
    entity_type: str | None
    entity_id: str | None
    period_start: date
    period_end: date
    grain: str
    value: Plain | None
    value_status: str
    currency: str | None
    dimensions: dict[str, Any]
    data_realm: str
    supersedes_id: UUID | None
    observed_at: datetime


@router.post(
    "/measurement/sources/{source_id}/sync-runs",
    response_model=SyncRunOut,
    status_code=201,
    responses={
        200: {
            "model": SyncRunOut,
            "description": "Replay of an earlier run with the same idempotency key.",
        }
    },
)
async def upload_metrics(
    source_id: UUID,
    body: SyncRunIn,
    request: Request,
    response: Response,
    s: Manage,
    maker: Maker,
    store: Store,
) -> Any:
    raw = await request.body()
    async with tenant_session(s.ctx, maker) as session:
        source = await service.get_source(session, s.brand_id, source_id)
        result = await service.ingest(
            session,
            s.ctx,
            store,
            source,
            idempotency_key=body.idempotency_key,
            window_start=body.window_start,
            window_end=body.window_end,
            observations=[o.model_dump() for o in body.observations],
            raw=raw,
        )
        if result.created:
            # Unusual days in the upload (backlog 8.3.1); in a savepoint, so it stays.
            await anomalies.after_sync(session, s.ctx, source.id, result.run.id)
            # Posts people are tiring of (backlog 8.3.2), in a savepoint too.
            await fatigue.after_sync(session, s.ctx, source.id, result.run.id)
        else:
            response.status_code = 200
        return result.run


@router.get("/measurement/sources/{source_id}/sync-runs", response_model=list[SyncRunOut])
async def list_sync_runs(source_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        source = await service.get_source(session, s.brand_id, source_id)
        return (
            await session.scalars(
                select(SyncRun)
                .where(SyncRun.data_source_id == source.id)
                .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
                .limit(100)
            )
        ).all()


@router.get(
    "/measurement/sources/{source_id}/sync-runs/{run_id}/observations",
    response_model=list[ObservationOut],
)
async def list_run_observations(source_id: UUID, run_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        source = await service.get_source(session, s.brand_id, source_id)
        return (
            await session.scalars(
                select(MetricObservation)
                .where(
                    MetricObservation.data_source_id == source.id,
                    MetricObservation.sync_run_id == run_id,
                )
                .order_by(MetricObservation.id)
            )
        ).all()


# --- calculations --------------------------------------------------------------------------


class CalculationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kpi: Key
    period_start: date
    period_end: date
    channel: Label | None = None
    data_source_id: UUID | None = Field(
        default=None, description="Use one source when several report the same metric."
    )
    realm: Realm = Field(default="live", description="Demo and live data are never combined.")
    context: dict[str, str] = Field(default_factory=dict, max_length=10)


@router.post("/measurement/calculations", response_model=MetricValue, status_code=201)
async def calculate(body: CalculationIn, s: Read, maker: Maker) -> MetricValue:
    async with tenant_session(s.ctx, maker) as session:
        _, value = await service.calculate_kpi(
            session,
            s.ctx,
            s.brand_id,
            kpi_key=body.kpi,
            period_start=body.period_start,
            period_end=body.period_end,
            channel=body.channel,
            realm=body.realm,
            data_source_id=body.data_source_id,
            context=body.context,
        )
        return value


ContextItem = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}:[A-Za-z0-9_.:-]{1,60}$")]


class SeriesPointOut(BaseModel):
    period_start: date
    period_end: date
    value: MetricValue
    days: int = Field(description="Days in the bucket.")
    days_with_data: int = Field(
        description="Days the data used covers; fewer than ``days`` means a partial bucket."
    )


class SeriesOut(BaseModel):
    """A KPI per calendar bucket for a trend chart. Points are not stored; store one with
    ``POST …/measurement/calculations`` over its period to inspect its inputs."""

    kpi: str
    version: int
    unit: str
    granularity: Granularity
    period_start: date = Field(description="The first bucket's first day.")
    period_end: date = Field(description="The last bucket's last day.")
    realm: Realm
    channel: str | None
    data_source_id: UUID | None
    points: list[SeriesPointOut]
    source_ids: list[UUID] = Field(description="Sources whose observations the points used.")
    notes: list[str]


@router.get("/measurement/series", response_model=SeriesOut)
async def series(
    s: Read,
    maker: Maker,
    kpi: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")],
    period_start: date,
    period_end: date,
    granularity: Granularity = "day",
    channel: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z0-9_.:-]+$")] = None,
    data_source_id: UUID | None = None,
    realm: Realm = "live",
    context: Annotated[list[ContextItem], Query(max_length=10)] = [],  # noqa: B006
) -> SeriesOut:
    """The KPI once per day, week (Monday to Sunday) or month over whole calendar buckets,
    at most 120 points (422 ``too_many_points``). Each point follows the registry rules: a
    bucket without data is unavailable with its reason, never zero. ``context`` items are
    ``key:value`` (for example ``attribution_model:last_click``)."""
    pairs = dict(item.split(":", 1) for item in context)
    async with tenant_session(s.ctx, maker) as session:
        found = await service.kpi_series(
            session,
            s.brand_id,
            kpi_key=kpi,
            granularity=granularity,
            period_start=period_start,
            period_end=period_end,
            channel=channel,
            realm=realm,
            data_source_id=data_source_id,
            context=pairs,
        )
    return SeriesOut(
        kpi=found.kpi.key,
        version=found.kpi.version,
        unit=found.kpi.unit,
        granularity=found.granularity,
        period_start=found.period_start,
        period_end=found.period_end,
        realm=realm,
        channel=channel,
        data_source_id=data_source_id,
        points=[
            SeriesPointOut(
                period_start=p.period_start,
                period_end=p.period_end,
                value=p.value,
                days=(p.period_end - p.period_start).days + 1,
                days_with_data=p.days_with_data,
            )
            for p in found.points
        ],
        source_ids=found.source_ids,
        notes=found.notes,
    )


class OverviewItemOut(BaseModel):
    kpi: str
    version: int
    name: str
    category: str
    unit: str
    direction: Literal["higher_is_better", "lower_is_better"]
    targeted: bool = Field(description="An active objective of the brand targets this KPI.")
    now: MetricValue = Field(description="The last ``days`` full days.")
    before: MetricValue = Field(description="The ``days`` full days before them.")
    change: MetricValue = Field(description="Percent change, calculated; unavailable with why.")
    movement: Literal["up", "down", "flat", "unknown"]
    better: bool | None = Field(
        description="True when the move is the KPI's better direction, False when worse."
    )
    days_with_data: int = Field(description="Days of the last period the readings cover.")


class OverviewOut(BaseModel):
    """A brand's key numbers against the period before (method ``overview@1``)."""

    method: str
    days: int
    first_day: date
    last_day: date = Field(description="Included: yesterday in the brand's time zone.")
    before_first_day: date
    before_last_day: date
    time_zone: str
    realm: Realm
    items: list[OverviewItemOut]
    on_money_page: list[str] = Field(
        description="Objective KPIs worked out from orders and spend, shown on the Money page."
    )
    notes: list[str]


@router.get("/measurement/overview", response_model=OverviewOut)
async def overview(
    s: Read,
    maker: Maker,
    days: Annotated[int, Query(description="Full days in each period: 7, 30 or 90.")] = 30,
    realm: Realm = "live",
    last_day: Annotated[
        date | None, Query(description="Last day, included; yesterday in the brand's zone.")
    ] = None,
) -> OverviewOut:
    """The KPIs the brand's active objectives target, then common ones that have data, up
    to eight, each for the last ``days`` full days and the ``days`` before, with the change
    in percent. Read-only: nothing is stored. A value the data cannot support is
    unavailable with the reason, never zero."""
    if days not in results_overview.WINDOWS:
        raise ProblemError(422, "invalid_period", "days is 7, 30 or 90")
    async with tenant_session(s.ctx, maker) as session:
        found = await results_overview.overview(
            session, s.brand_id, days=days, now=datetime.now(UTC), realm=realm, last_day=last_day
        )
    p = found.periods
    return OverviewOut(
        method=results_overview.METHOD,
        days=p.days,
        first_day=p.first,
        last_day=p.last,
        before_first_day=p.before_first,
        before_last_day=p.before_last,
        time_zone=found.time_zone,
        realm=realm,
        items=[
            OverviewItemOut(
                kpi=i.kpi.key,
                version=i.kpi.version,
                name=i.kpi.name,
                category=i.kpi.category,
                unit=i.kpi.unit,
                direction=i.kpi.direction,
                targeted=i.targeted,
                now=i.now,
                before=i.before,
                change=i.change.value,
                movement=i.change.movement,
                better=i.change.better,
                days_with_data=i.days_with_data,
            )
            for i in found.items
        ],
        on_money_page=found.on_money_page,
        notes=found.notes,
    )


class CalculationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kpi_key: str
    kpi_version: int
    scope: dict[str, Any]
    period_start: date
    period_end: date
    status: str
    value: Plain | None
    unit: str
    currency: str | None
    classification: str
    reason: str | None
    notes: list[str]
    inputs: dict[str, Any]
    provisional: bool
    data_realm: str
    computed_by_type: str
    computed_by_id: UUID | None
    computed_at: datetime


class ExplainOut(BaseModel):
    """Where a number came from: the formula version, every observation it used, the
    runs that delivered them (with the raw payload hash) and their sources."""

    calculation: CalculationOut
    formula: str
    observations: list[ObservationOut]
    runs: list[SyncRunOut]
    sources: list[SourceOut]


@router.get("/measurement/calculations/{calculation_id}/explain", response_model=ExplainOut)
async def explain(calculation_id: UUID, s: Read, maker: Maker) -> ExplainOut:
    async with tenant_session(s.ctx, maker) as session:
        found = await service.explain(session, s.brand_id, calculation_id)
        return ExplainOut(
            calculation=CalculationOut.model_validate(found.calculation),
            formula=found.formula,
            observations=[ObservationOut.model_validate(o) for o in found.observations],
            runs=[SyncRunOut.model_validate(r) for r in found.runs],
            sources=[source_out(x, datetime.now(UTC)) for x in found.sources],
        )
