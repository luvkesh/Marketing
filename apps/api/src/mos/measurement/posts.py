"""The numbers of one published post (backlog 5.5.1).

A connector that reads post metrics stores them as lifetime observations of entity
``post`` (the platform's id for it), from the post's day to the day the numbers are as of.
Each sync adds that day's snapshot; a post's numbers are its newest snapshot. KPIs over it
come from the versioned registry, in code, and every value traces to the observations it
used and the platform responses they came from. A metric the platform withheld or does
not report is unavailable with the reason, never zero.
"""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.measurement.engine import unavailable
from mos.measurement.models import DataSource, MetricObservation, SyncRun
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.service import evaluate
from mos.measurement.values import MetricValue

POST_ENTITY = "post"
# Reach and engagement for a post; each KPI says which inputs it needs.
POST_KPIS = ("impressions", "er_impressions", "er_reach", "ctr")


@dataclass(frozen=True)
class PostMetrics:
    values: list[MetricValue]
    # The day the numbers are as of, when any were read.
    as_of: date | None
    observations: list[MetricObservation]
    runs: list[SyncRun]
    source: DataSource | None


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


def none_read(reason: str) -> PostMetrics:
    """Every number unavailable, for a post whose numbers cannot be read."""
    return PostMetrics(
        [unavailable(_kpi(k), reason, [], {}) for k in POST_KPIS], None, [], [], None
    )


async def newest_snapshot(
    session: AsyncSession, brand_id: UUID, source: DataSource, post_ref: str
) -> list[MetricObservation]:
    """The post's newest lifetime snapshot from the source (every metric read as of its
    newest day, none superseded), ordered by id; empty when none was read."""
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.entity_type == POST_ENTITY,
                MetricObservation.entity_id == post_ref,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_end.desc(), MetricObservation.id)
        )
    )
    return [o for o in rows if o.period_end == rows[0].period_end] if rows else []


async def post_metrics(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    post_ref: str,
    today: date,
) -> PostMetrics:
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return none_read("The account's numbers are not stored here.")
    latest = await newest_snapshot(session, brand_id, source, post_ref)
    if not latest:
        reason = "No numbers have been read for this post yet."
        return PostMetrics(none_read(reason).values, None, [], [], source)
    as_of = latest[0].period_end
    values: list[MetricValue] = []
    used_ids: set[UUID] = set()
    for key in POST_KPIS:
        kpi = _kpi(key)
        found = [(o, source) for o in latest if o.metric_key in kpi.inputs]
        missing = sorted(set(kpi.inputs) - {o.metric_key for o, _ in found})
        if missing:
            value = unavailable(
                kpi, f"The platform does not report {', '.join(missing)} for a post.", [], {}
            )
            provisional = False
        else:
            value, used, provisional = evaluate(kpi, found, today)
            used_ids.update(used)
        value.period = (latest[0].period_start, as_of)
        value.data_realm = source.data_realm
        value.provisional = provisional
        values.append(value)
    used_rows = [o for o in latest if o.id in used_ids]
    run_ids = sorted({o.sync_run_id for o in used_rows})
    runs = list(
        await session.scalars(
            select(SyncRun).where(SyncRun.id.in_(run_ids)).order_by(SyncRun.started_at)
        )
    )
    return PostMetrics(values, as_of, used_rows, runs, source)
