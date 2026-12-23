"""Unusual changes in a brand's daily numbers (backlog 8.3.1).

After each sync (a connector sync in ``integrations.sync``, or an upload), the days it wrote
are checked per channel and KPI: the KPI's daily series is read with the same engine and
registry as a trend chart (``service.kpi_series``), and each day is scored with
``robust_z@1`` against the days before it. A day beyond the threshold is stored once as a
``metric_anomaly`` (one per series and day: a later sync of the same day adds nothing),
audited and put on the brand's event stream as ``measurement.anomaly.detected``. A person
acknowledges or dismisses it.

- Missing is never zero: a day without a value is not checked, and days without a value
  are left out of the baseline; thin history gives ``unavailable`` with the reason.
- Realms stay apart: a demo source's sync checks the demo series only.
- The check runs in a savepoint after the sync's own writes; if it fails, the sync is kept
  and the failure is logged.
- Observational only: an anomaly says what was seen, never what caused it.

Checked per sync: the days within ``MAX_CHECK_DAYS`` of the newest day it wrote (a 92-day
backfill checks its last two weeks), for each KPI of the registry (latest version, no
required context) whose inputs the sync reported for that channel. Rows without a channel
are not checked.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.measurement import robust_z
from mos.measurement.models import DataSource, MetricAnomaly, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.service import SeriesPoint, kpi_series
from mos.outbox import service as outbox

logger = logging.getLogger(__name__)

DETECTED: Final = "measurement.anomaly.detected"
ACKNOWLEDGED: Final = "measurement.anomaly.acknowledged"
DISMISSED: Final = "measurement.anomaly.dismissed"
MAX_CHECK_DAYS: Final = 14
MAX_LIST: Final = 200


@dataclass(frozen=True)
class DayCheck:
    kpi: KpiDefinition
    channel: str
    realm: str
    check: robust_z.Check
    # The day's point as the engine gave it (classification, unit, currency).
    point: SeriesPoint | None
    anomaly: MetricAnomaly | None = None
    created: bool = False


@dataclass(frozen=True)
class AfterSync:
    checks: list[DayCheck]

    @property
    def detected(self) -> list[MetricAnomaly]:
        return [c.anomaly for c in self.checks if c.created and c.anomaly is not None]


def _value(point: SeriesPoint | None) -> Decimal | None:
    """A whole day's value, or None (no data, an unavailable KPI, or a partial day)."""
    if point is None or point.value.status != "ok" or point.value.value is None:
        return None
    if point.days_with_data != 1:
        return None
    return Decimal(point.value.value)


async def check_days(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kpi: KpiDefinition,
    channel: str,
    days: list[date],
    realm: str,
) -> list[DayCheck]:
    """Score each day (read only). ``days`` must lie within ``MAX_CHECK_DAYS``."""
    if not days:
        return []
    first, last = min(days), max(days)
    if (last - first).days >= MAX_CHECK_DAYS:
        raise ProblemError(422, "too_many_days", f"check at most {MAX_CHECK_DAYS} days at once")
    series = await kpi_series(
        session,
        brand_id,
        kpi_key=kpi.key,
        granularity="day",
        period_start=first - timedelta(days=robust_z.LOOKBACK_DAYS),
        period_end=last,
        channel=channel,
        realm=realm,
    )
    points = {p.period_start: p for p in series.points}
    history = {d: _value(p) for d, p in points.items()}
    out: list[DayCheck] = []
    for day in sorted(set(days)):
        point = points.get(day)
        result = robust_z.check(history, day, history.get(day), floor=floor_of(kpi))
        if result.status == "unavailable" and result.value is None and point is not None:
            reason = point.value.reason or (
                "only part of the day has data" if point.days_with_data != 1 else None
            )
            if reason:
                result = robust_z.Check(day, "unavailable", reason=f"no value for {day}: {reason}")
        out.append(DayCheck(kpi, channel, realm, result, point))
    return out


# Inputs that can be below zero (a margin, a contribution, a vote score).
_SIGNED_INPUTS: Final = ("margin", "contribution", "score")


def floor_of(kpi: KpiDefinition) -> Decimal | None:
    """Zero for a KPI that is never negative: no subtraction in its formula and no input
    that can be below zero (costs, counts, rates). ``None`` for any other."""
    if "-" in kpi.formula or any(part in name for name in kpi.inputs for part in _SIGNED_INPUTS):
        return None
    return Decimal(0)


def shown_low(kpi: KpiDefinition | None, low: Decimal) -> Decimal:
    """A stored range's low end as shown: at the KPI's floor at least (anomalies recorded
    before the floor existed may hold a negative cost)."""
    floor = floor_of(kpi) if kpi is not None else None
    return low if floor is None else max(floor, low)


def _baseline(check: robust_z.Check) -> dict[str, Any]:
    assert check.baseline is not None  # noqa: S101 (an anomaly has a baseline)
    return {
        "mode": check.baseline.mode,
        "days": [d.isoformat() for d in check.baseline.days],
        "values": [str(v) for v in check.baseline.values],
        "median": str(check.median),
        "spread": str(check.spread),
        "spread_kind": check.spread_kind,
        "threshold": str(robust_z.THRESHOLD),
    }


async def _record(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, day: DayCheck, run_id: UUID | None
) -> DayCheck:
    c = day.check
    if (
        c.value is None
        or c.score is None
        or day.point is None
        or c.expected_low is None
        or c.expected_high is None
        or c.direction is None
    ):
        raise ValueError("only a scored anomaly is recorded")
    row_id = uuid7()
    inserted = await session.scalar(
        insert(MetricAnomaly)
        .values(
            id=row_id,
            organization_id=ctx.org_id,
            brand_id=brand_id,
            channel=day.channel,
            kpi_key=day.kpi.key,
            kpi_version=day.kpi.version,
            day=c.day,
            value=c.value,
            unit=day.kpi.unit,
            currency=day.point.value.currency,
            classification=day.point.value.classification,
            expected_low=c.expected_low,
            expected_high=c.expected_high,
            score=c.score,
            direction=c.direction,
            method=robust_z.METHOD,
            baseline=_baseline(c),
            data_realm=day.realm,
            sync_run_id=run_id,
            status="new",
        )
        .on_conflict_do_nothing(constraint="uq_metric_anomaly_series_day")
        .returning(MetricAnomaly.id)
    )
    if inserted is None:
        existing = await session.scalar(
            select(MetricAnomaly).where(
                MetricAnomaly.brand_id == brand_id,
                MetricAnomaly.channel == day.channel,
                MetricAnomaly.kpi_key == day.kpi.key,
                MetricAnomaly.kpi_version == day.kpi.version,
                MetricAnomaly.data_realm == day.realm,
                MetricAnomaly.day == c.day,
            )
        )
        return DayCheck(day.kpi, day.channel, day.realm, c, day.point, existing, created=False)
    row = await session.get(MetricAnomaly, row_id)
    assert row is not None  # noqa: S101 (just inserted)
    data = {
        "anomaly_id": str(row.id),
        "kpi": day.kpi.ref,
        "channel": day.channel,
        "day": c.day.isoformat(),
        "value": str(c.value),
        "expected_low": str(c.expected_low),
        "expected_high": str(c.expected_high),
        "score": str(c.score),
        "direction": c.direction,
        "method": robust_z.METHOD,
        "realm": day.realm,
        "sync_run_id": str(run_id) if run_id else None,
    }
    await audit.record(session, ctx, DETECTED, "metric_anomaly", row.id, data)
    await outbox.emit(session, ctx, DETECTED, "metric_anomaly", row.id, data, brand_id=brand_id)
    return DayCheck(day.kpi, day.channel, day.realm, c, day.point, row, created=True)


def _kpis_for(metric_keys: set[str]) -> list[KpiDefinition]:
    return [
        k for k in registry().latest() if not k.requires_context and set(k.inputs) <= metric_keys
    ]


async def detect_for_run(
    session: AsyncSession, ctx: OrgContext, source: DataSource, run_id: UUID
) -> AfterSync:
    """Check the days one sync run wrote, and store what is unusual."""
    rows = (
        await session.execute(
            select(
                MetricObservation.channel,
                MetricObservation.metric_key,
                MetricObservation.period_start,
            )
            .where(
                MetricObservation.sync_run_id == run_id,
                MetricObservation.period_start == MetricObservation.period_end,
                MetricObservation.channel.is_not(None),
            )
            .distinct()
        )
    ).all()
    keys: dict[str, set[str]] = defaultdict(set)
    days: dict[str, set[date]] = defaultdict(set)
    for channel, metric, on in rows:
        if channel is not None:
            keys[channel].add(metric)
            days[channel].add(on)
    checks: list[DayCheck] = []
    for channel in sorted(keys):
        newest = max(days[channel])
        recent = sorted(d for d in days[channel] if (newest - d).days < MAX_CHECK_DAYS)
        for kpi in _kpis_for(keys[channel]):
            for found in await check_days(
                session,
                source.brand_id,
                kpi=kpi,
                channel=channel,
                days=recent,
                realm=source.data_realm,
            ):
                if found.check.anomaly:
                    found = await _record(session, ctx, source.brand_id, found, run_id)
                checks.append(found)
    return AfterSync(checks)


async def after_sync(
    session: AsyncSession, ctx: OrgContext, data_source_id: UUID, run_id: UUID
) -> AfterSync | None:
    """``detect_for_run`` in a savepoint: a failure is logged and rolled back to it, and
    the sync's own writes are kept. Returns None when it failed."""
    source = await session.get(DataSource, data_source_id)
    if source is None:
        return None
    try:
        async with session.begin_nested():
            return await detect_for_run(session, ctx, source, run_id)
    except Exception:
        logger.exception("anomaly check failed after sync run %s", run_id)
        return None


# --- reading and acting ----------------------------------------------------------------------


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    realm: str | None = None,
    kpi_key: str | None = None,
    channel: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MetricAnomaly]:
    query = select(MetricAnomaly).where(MetricAnomaly.brand_id == brand_id)
    if status is not None:
        query = query.where(MetricAnomaly.status == status)
    if realm is not None:
        query = query.where(MetricAnomaly.data_realm == realm)
    if kpi_key is not None:
        query = query.where(MetricAnomaly.kpi_key == kpi_key)
    if channel is not None:
        query = query.where(MetricAnomaly.channel == channel)
    query = query.order_by(MetricAnomaly.day.desc(), MetricAnomaly.id.desc())
    return list(await session.scalars(query.limit(min(limit, MAX_LIST)).offset(offset)))


async def get(session: AsyncSession, brand_id: UUID, anomaly_id: UUID) -> MetricAnomaly:
    row = await session.get(MetricAnomaly, anomaly_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("anomaly")
    return row


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    anomaly_id: UUID,
    status: Literal["acknowledged", "dismissed"],
    note: str | None,
) -> MetricAnomaly:
    """A person has looked at a new anomaly: acknowledged (it is real) or dismissed (not
    worth attention), with who and when. Each happens once."""
    if ctx.user_id is None:
        raise ProblemError(403, "people_only", "a person acknowledges or dismisses an anomaly")
    row = await session.get(MetricAnomaly, anomaly_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("anomaly")
    if row.status != "new":
        raise ProblemError(409, f"already_{row.status}", f"this anomaly is {row.status}")
    row.status, row.acted_by, row.acted_at, row.note = (
        status,
        ctx.user_id,
        datetime.now(UTC),
        note,
    )
    await session.flush()
    await audit.record(
        session,
        ctx,
        ACKNOWLEDGED if status == "acknowledged" else DISMISSED,
        "metric_anomaly",
        row.id,
        {"kpi": f"{row.kpi_key}@{row.kpi_version}", "day": row.day.isoformat(), "note": note},
    )
    return row
