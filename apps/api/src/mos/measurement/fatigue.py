"""Creative fatigue: people are tiring of this post (backlog 8.3.2).

``fatigue@1`` is a fixed, versioned rule in code (P8 ground rules: statistics are code).

What the platforms report: a post's numbers are lifetime snapshots (entity ``post``, grain
``lifetime``, one per day the account syncs) with impressions, reach, clicks and
engagements where the platform has them. Ad campaign syncs report daily spend, impressions
and clicks but no reach, and daily reach cannot be added up across days, so a campaign's
frequency is unknown and it is not judged (``unavailable`` with the reason).

For each day ``d`` of the 28 days ending at the post's newest snapshot:

- its rate is the registry KPI (``ctr`` from clicks, ``er_impressions`` from engagements)
  evaluated on what the day added: the snapshot at ``d`` minus the one at ``d - 1``. A day
  without both snapshots, with no new impressions or with a count that went down (a
  restatement) has no rate: it is left out, never zero;
- its frequency is lifetime impressions over lifetime reach at ``d`` (how many times, on
  average, each person reached has seen it). A withheld or zero reach gives no frequency.

A day with both is used. With at least 7 used days, fatigue is found when the Mann-Kendall
test shows frequency rising and the rate falling, each with a two-sided p below 0.05, and
the Theil-Sen fitted rate fell by at least 10% from the first used day to the last. It is
stored once per post, rate KPI and method (``creative_fatigue``), audited, and emitted as
``measurement.fatigue.detected``. Observational: frequency and the rate moved together; the
note does not claim one caused the other.

The check runs after each sync that wrote lifetime post snapshots, in a savepoint, like
anomalies (8.3.1).
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.measurement import trend_test
from mos.measurement.models import CreativeFatigue, DataSource, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.outbox import service as outbox

logger = logging.getLogger(__name__)

METHOD: Final = "fatigue@1"
WINDOW_DAYS: Final = 28
MIN_DAYS: Final = 7
ALPHA: Final = Decimal("0.05")
MIN_DECLINE: Final = Decimal("0.10")
RATE_KPIS: Final = ("ctr", "er_impressions")
SNAPSHOT_METRICS: Final = ("impressions", "reach", "clicks", "engagements")
MAX_ENTITIES: Final = 500
MAX_LIST: Final = 200
DETECTED: Final = "measurement.fatigue.detected"
ACKNOWLEDGED: Final = "measurement.fatigue.acknowledged"
DISMISSED: Final = "measurement.fatigue.dismissed"
_PLACES: Final = Decimal("0.000001")


@dataclass(frozen=True)
class Day:
    day: date
    rate: Decimal
    frequency: Decimal
    observation_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class Judgement:
    kpi: KpiDefinition
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    days: list[Day] = field(default_factory=list)
    fatigued: bool = False
    rate_trend: trend_test.MannKendall | None = None
    frequency_trend: trend_test.MannKendall | None = None
    rate_fit: trend_test.TheilSen | None = None
    frequency_fit: trend_test.TheilSen | None = None

    @property
    def first_day(self) -> date | None:
        return self.days[0].day if self.days else None

    @property
    def last_day(self) -> date | None:
        return self.days[-1].day if self.days else None

    def fitted(self) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        """The rate fitted (Theil-Sen) and the frequency as computed, at the first and last
        used day. Frequency is lifetime and smooth; the daily rate is noisy, so it is fitted."""
        if not (self.rate_fit and self.frequency_fit and self.days):
            raise ValueError("only a judged series has a fit")
        span = (self.days[-1].day - self.days[0].day).days
        return (
            self.rate_fit.at(0),
            self.rate_fit.at(span),
            self.days[0].frequency,
            self.days[-1].frequency,
        )


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


Snapshots = dict[date, dict[str, tuple[Decimal, UUID]]]


def daily(snapshots: Snapshots, kpi: KpiDefinition, last: date) -> list[Day]:
    """The used days of the window ending at ``last`` (see the module docstring)."""
    numerator = next(k for k in kpi.inputs if k != "impressions")
    out: list[Day] = []
    for k in range(WINDOW_DAYS - 1, -1, -1):
        d = last - timedelta(days=k)
        now, before = snapshots.get(d), snapshots.get(d - timedelta(days=1))
        if now is None or before is None:
            continue
        if not all(m in s for s in (now, before) for m in ("impressions", numerator)):
            continue
        added = {m: now[m][0] - before[m][0] for m in ("impressions", numerator)}
        if added["impressions"] <= 0 or added[numerator] < 0:
            continue
        if "reach" not in now or now["reach"][0] <= 0:
            continue
        rate = kpi.parsed.evaluate(dict(added))
        frequency = now["impressions"][0] / now["reach"][0]
        ids = sorted(
            {now[m][1] for m in ("impressions", numerator, "reach")}
            | {before[m][1] for m in ("impressions", numerator)}
        )
        out.append(Day(d, rate.quantize(_PLACES), frequency.quantize(_PLACES), tuple(ids)))
    return out


def judge(snapshots: Snapshots, kpi: KpiDefinition) -> Judgement:
    if not snapshots:
        return Judgement(
            kpi,
            "unavailable",
            "no lifetime snapshots of reach and impressions as of each day: an ad "
            "campaign's syncs report no reach, so how often people saw it is unknown",
        )
    days = daily(snapshots, kpi, max(snapshots))
    if len(days) < MIN_DAYS:
        return Judgement(
            kpi,
            "unavailable",
            f"thin history: {len(days)} of the {WINDOW_DAYS} days up to {max(snapshots)} have "
            f"both a daily {kpi.name.lower()} and a frequency; at least {MIN_DAYS} are needed",
            days,
        )
    first = days[0].day
    xs = [(d.day - first).days for d in days]
    rates = [d.rate for d in days]
    freqs = [d.frequency for d in days]
    rate_mk, freq_mk = trend_test.mann_kendall(rates), trend_test.mann_kendall(freqs)
    rate_fit, freq_fit = trend_test.theil_sen(xs, rates), trend_test.theil_sen(xs, freqs)
    start, end = rate_fit.at(0), rate_fit.at(xs[-1])
    fell_enough = start > 0 and (start - end) / start >= MIN_DECLINE
    fatigued = (
        freq_mk.direction > 0
        and freq_mk.p_value < ALPHA
        and rate_mk.direction < 0
        and rate_mk.p_value < ALPHA
        and fell_enough
    )
    return Judgement(kpi, "ok", None, days, fatigued, rate_mk, freq_mk, rate_fit, freq_fit)


def _round(value: Decimal, places: int) -> str:
    q = Decimal(1).scaleb(-places)
    return format(value.quantize(q, rounding=ROUND_HALF_EVEN), "f")


def summary(j: Judgement) -> str:
    """The plain-words note, with the numbers."""
    r0, r1, f0, f1 = j.fitted()
    unit = "%" if j.kpi.unit == "percent" else ""
    span = len(j.days)
    return (
        f"People are tiring of this: its {j.kpi.name.lower()} fell from about "
        f"{_round(r0, j.kpi.decimals)}{unit} to {_round(r1, j.kpi.decimals)}{unit} over "
        f"{span} days ({j.first_day} to {j.last_day}) while the people reaching it saw it "
        f"{_round(f0, 1)} to {_round(f1, 1)} times each on average. We saw these move "
        "together; we have not proven one caused the other."
    )


async def snapshots_of(
    session: AsyncSession, source: DataSource, entity_type: str, entity_id: str
) -> Snapshots:
    """The entity's present lifetime numbers per day they are as of (newest version)."""
    newer = aliased(MetricObservation)
    rows = await session.scalars(
        select(MetricObservation)
        .where(
            MetricObservation.brand_id == source.brand_id,
            MetricObservation.data_source_id == source.id,
            MetricObservation.entity_type == entity_type,
            MetricObservation.entity_id == entity_id,
            MetricObservation.grain == "lifetime",
            MetricObservation.metric_key.in_(SNAPSHOT_METRICS),
            MetricObservation.value.is_not(None),
            ~exists().where(newer.supersedes_id == MetricObservation.id),
        )
        .order_by(MetricObservation.period_end, MetricObservation.metric_key, MetricObservation.id)
    )
    out: Snapshots = {}
    for o in rows:
        assert o.value is not None  # noqa: S101 (filtered)
        out.setdefault(o.period_end, {})[o.metric_key] = (Decimal(o.value), o.id)
    return out


async def check(
    session: AsyncSession, source: DataSource, entity_type: str, entity_id: str, kpi_key: str
) -> Judgement:
    """Judge one entity and rate KPI (read only)."""
    if kpi_key not in RATE_KPIS:
        raise ProblemError(422, "unknown_kpi", f"fatigue is judged on {', '.join(RATE_KPIS)}")
    return judge(await snapshots_of(session, source, entity_type, entity_id), _kpi(kpi_key))


def _series(j: Judgement) -> dict[str, Any]:
    if not (j.rate_trend and j.frequency_trend):
        raise ValueError("only a judged series has a fit")
    return {
        "days": [d.day.isoformat() for d in j.days],
        "rates": [str(d.rate) for d in j.days],
        "frequencies": [str(d.frequency) for d in j.days],
        "observation_ids": sorted({str(i) for d in j.days for i in d.observation_ids}),
        "rate_s": j.rate_trend.s,
        "frequency_s": j.frequency_trend.s,
        "alpha": str(ALPHA),
        "min_decline": str(MIN_DECLINE),
    }


async def _record(
    session: AsyncSession,
    ctx: OrgContext,
    source: DataSource,
    channel: str | None,
    entity_type: str,
    entity_id: str,
    j: Judgement,
    run_id: UUID | None,
) -> CreativeFatigue | None:
    """Store a fatigued judgement once; None when it was already stored."""
    if not (j.fatigued and j.rate_fit and j.frequency_fit):
        raise ValueError("only a judged series has a fit")
    if not (j.rate_trend and j.frequency_trend):
        raise ValueError("only a judged series has a fit")
    r0, r1, f0, f1 = j.fitted()
    row_id = uuid7()
    text = summary(j)
    inserted = await session.scalar(
        insert(CreativeFatigue)
        .values(
            id=row_id,
            organization_id=ctx.org_id,
            brand_id=source.brand_id,
            data_source_id=source.id,
            channel=channel,
            entity_type=entity_type,
            entity_id=entity_id,
            kpi_key=j.kpi.key,
            kpi_version=j.kpi.version,
            first_day=j.first_day,
            last_day=j.last_day,
            days_used=len(j.days),
            rate_start=r0.quantize(_PLACES),
            rate_end=r1.quantize(_PLACES),
            rate_slope=j.rate_fit.slope.quantize(_PLACES),
            rate_p_value=j.rate_trend.p_value,
            frequency_start=f0.quantize(_PLACES),
            frequency_end=f1.quantize(_PLACES),
            frequency_slope=j.frequency_fit.slope.quantize(_PLACES),
            frequency_p_value=j.frequency_trend.p_value,
            method=METHOD,
            series=_series(j),
            summary=text,
            data_realm=source.data_realm,
            sync_run_id=run_id,
            status="new",
        )
        .on_conflict_do_nothing(constraint="uq_creative_fatigue_entity_kpi")
        .returning(CreativeFatigue.id)
    )
    if inserted is None:
        return None
    data = {
        "fatigue_id": str(row_id),
        "entity_type": entity_type,
        "entity_id": entity_id,
        "kpi": j.kpi.ref,
        "first_day": str(j.first_day),
        "last_day": str(j.last_day),
        "rate_p_value": str(j.rate_trend.p_value),
        "frequency_p_value": str(j.frequency_trend.p_value),
        "method": METHOD,
        "realm": source.data_realm,
        "sync_run_id": str(run_id) if run_id else None,
    }
    await audit.record(session, ctx, DETECTED, "creative_fatigue", row_id, data)
    await outbox.emit(
        session, ctx, DETECTED, "creative_fatigue", row_id, data, brand_id=source.brand_id
    )
    return await session.get(CreativeFatigue, row_id)


@dataclass(frozen=True)
class AfterSync:
    judged: list[tuple[str, str, Judgement]]
    detected: list[CreativeFatigue]


async def detect_for_run(
    session: AsyncSession, ctx: OrgContext, source: DataSource, run_id: UUID
) -> AfterSync:
    """Judge every entity the run wrote lifetime snapshots for, and store what tires."""
    rows = (
        await session.execute(
            select(
                MetricObservation.entity_type,
                MetricObservation.entity_id,
                MetricObservation.channel,
            )
            .where(
                MetricObservation.sync_run_id == run_id,
                MetricObservation.grain == "lifetime",
                MetricObservation.metric_key == "reach",
                MetricObservation.entity_type.is_not(None),
                MetricObservation.entity_id.is_not(None),
            )
            .distinct()
            .order_by(MetricObservation.entity_type, MetricObservation.entity_id)
            .limit(MAX_ENTITIES)
        )
    ).all()
    judged: list[tuple[str, str, Judgement]] = []
    detected: list[CreativeFatigue] = []
    for entity_type, entity_id, channel in rows:
        if entity_type is None or entity_id is None:
            continue
        snaps = await snapshots_of(session, source, entity_type, entity_id)
        for key in RATE_KPIS:
            j = judge(snaps, _kpi(key))
            judged.append((entity_type, entity_id, j))
            if j.fatigued:
                row = await _record(
                    session, ctx, source, channel, entity_type, entity_id, j, run_id
                )
                if row is not None:
                    detected.append(row)
    return AfterSync(judged, detected)


async def after_sync(
    session: AsyncSession, ctx: OrgContext, data_source_id: UUID, run_id: UUID
) -> AfterSync | None:
    """``detect_for_run`` in a savepoint: a failure is logged, the sync is kept."""
    source = await session.get(DataSource, data_source_id)
    if source is None:
        return None
    try:
        async with session.begin_nested():
            return await detect_for_run(session, ctx, source, run_id)
    except Exception:
        logger.exception("fatigue check failed after sync run %s", run_id)
        return None


# --- reading and acting ----------------------------------------------------------------------


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    realm: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[CreativeFatigue]:
    query = select(CreativeFatigue).where(CreativeFatigue.brand_id == brand_id)
    if status is not None:
        query = query.where(CreativeFatigue.status == status)
    if realm is not None:
        query = query.where(CreativeFatigue.data_realm == realm)
    query = query.order_by(CreativeFatigue.last_day.desc(), CreativeFatigue.id.desc())
    return list(await session.scalars(query.limit(min(limit, MAX_LIST)).offset(offset)))


async def source_of(session: AsyncSession, brand_id: UUID, source_id: UUID) -> DataSource:
    source = await session.get(DataSource, source_id)
    if source is None or source.brand_id != brand_id:
        raise not_found("data source")
    return source


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fatigue_id: UUID,
    status: Literal["acknowledged", "dismissed"],
    note: str | None,
) -> CreativeFatigue:
    """A person has looked at it: acknowledged or dismissed, once."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person acknowledges or dismisses a fatigue note")
    row = await session.get(CreativeFatigue, fatigue_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("fatigue note")
    if row.status != "new":
        raise ProblemError(409, f"already_{row.status}", f"this note is {row.status}")
    row.status, row.acted_by, row.acted_at, row.note = status, ctx.user_id, datetime.now(UTC), note
    await session.flush()
    await audit.record(
        session,
        ctx,
        ACKNOWLEDGED if status == "acknowledged" else DISMISSED,
        "creative_fatigue",
        row.id,
        {"kpi": f"{row.kpi_key}@{row.kpi_version}", "entity_id": row.entity_id, "note": note},
    )
    return row
