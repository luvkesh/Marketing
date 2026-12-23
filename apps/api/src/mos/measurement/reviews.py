"""The stars and the number of reviews a day, for the ``review_rating`` KPI.

A review platform's sync hands over reviews, not numbers, and may return only part of a day
(Google Play: those written or changed in the last week). So the day's totals are counted
from the reviews kept (``mos.reputation``), which calls ``record`` with them after each sync:
``review_count`` and ``rating_points`` (the stars added up), one row each per connected
account and day. The account is the row's entity, so two locations on one channel add up
instead of being taken for the same number reported twice.

A day whose totals did not change is skipped; a changed one (a new review, or one edited to
other stars) supersedes the earlier row, so history is kept and nothing counts twice. A day
with no review has no row: no reviews is unavailable, never zero.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import exists, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.measurement.models import DataSource, MetricObservation, SyncRun

ACCOUNT_ENTITY: Final = "review_account"
COUNT: Final = "review_count"
POINTS: Final = "rating_points"
KEYS: Final = (COUNT, POINTS)


@dataclass(frozen=True)
class DayTotal:
    count: int
    points: int
    # The sync run whose stored platform response the day's totals come from.
    sync_run_id: UUID


async def begin(session: AsyncSession, account_id: UUID, sync_run_id: UUID) -> tuple[UUID, bool]:
    """One recording per account at a time (until the transaction ends), so call it before
    counting. Returns the run's data source, and whether the account has no totals yet."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"review_totals:{account_id}"},
    )
    run = await session.get(SyncRun, sync_run_id)
    if run is None:
        raise not_found("sync run")
    known = await session.scalar(
        select(
            exists().where(
                MetricObservation.data_source_id == run.data_source_id,
                MetricObservation.metric_key == COUNT,
                MetricObservation.entity_type == ACCOUNT_ENTITY,
                MetricObservation.entity_id == str(account_id),
            )
        )
    )
    return run.data_source_id, not known


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    source_id: UUID,
    account_id: UUID,
    days: Mapping[date, DayTotal],
) -> int:
    """Stores the totals of these days; returns the rows written."""
    if not days:
        return 0
    source = await session.get(DataSource, source_id)
    if source is None:
        raise not_found("data source")
    newer = aliased(MetricObservation)
    current = {
        (o.period_start, o.metric_key): o
        for o in await session.scalars(
            select(MetricObservation).where(
                MetricObservation.data_source_id == source.id,
                MetricObservation.metric_key.in_(KEYS),
                MetricObservation.entity_type == ACCOUNT_ENTITY,
                MetricObservation.entity_id == str(account_id),
                MetricObservation.period_start >= min(days),
                MetricObservation.period_start <= max(days),
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
        )
    }
    rows = []
    for day, total in sorted(days.items()):
        for key, value in ((COUNT, total.count), (POINTS, total.points)):
            old = current.get((day, key))
            if old is None and total.count == 0:
                continue
            if old is not None and old.value == value:
                continue
            rows.append(
                MetricObservation(
                    organization_id=ctx.org_id,
                    brand_id=source.brand_id,
                    data_source_id=source.id,
                    sync_run_id=total.sync_run_id,
                    metric_key=key,
                    channel=source.channel,
                    entity_type=ACCOUNT_ENTITY,
                    entity_id=str(account_id),
                    period_start=day,
                    period_end=day,
                    grain="day",
                    value=Decimal(value),
                    value_status="present",
                    dimensions={},
                    data_realm=source.data_realm,
                    supersedes_id=old.id if old is not None else None,
                )
            )
    if not rows:
        return 0
    session.add_all(rows)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.review_totals.recorded",
        "data_source",
        source.id,
        {
            "integration_account_id": str(account_id),
            "written": len(rows),
            "first_day": min(r.period_start for r in rows).isoformat(),
            "last_day": max(r.period_start for r in rows).isoformat(),
        },
    )
    return len(rows)
