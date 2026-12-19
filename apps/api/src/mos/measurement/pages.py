"""One page's numbers over a window, as measurement holds them (backlog 6.3.2).

A page numbers source (Search Console, Google Analytics) stores one observation per page
(entity ``page``, its URL), metric and day. A window's value is its registry KPI over the
page's days in that window, from that one source; it is given only when every day of the
window has been read for every input (a value or a reasoned gap), so two windows compared
always cover the same number of days. A day read with no number (not final yet, withheld)
makes the value unavailable with the engine's reason, never a smaller sum.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.connectors.pages import PAGE_ENTITY
from mos.measurement.engine import unavailable
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.service import evaluate
from mos.measurement.values import MetricValue

# Per source family, in the order people read them.
PAGE_KPIS = (
    "page_clicks",
    "page_impressions",
    "page_ctr",
    "page_search_position",
    "landing_sessions",
    "landing_key_events",
    "landing_key_event_rate",
)


@dataclass(frozen=True)
class WindowValue:
    value: MetricValue
    # Days of the window read for every input of the KPI.
    days_read: int


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


def kpis_for(metrics: tuple[str, ...]) -> list[KpiDefinition]:
    """The page KPIs a source with these metrics can give."""
    return [k for k in map(_kpi, PAGE_KPIS) if set(k.inputs) <= set(metrics)]


async def page_windows(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    url: str,
    kpis: list[KpiDefinition],
    windows: list[tuple[date, date]],
    today: date,
) -> list[list[WindowValue]]:
    """For each window, each KPI's value over the page's days in it from this source."""
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id or not windows:
        return [[] for _ in windows]
    inputs = sorted({name for k in kpis for name in k.inputs})
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.metric_key.in_(inputs),
                MetricObservation.entity_type == PAGE_ENTITY,
                MetricObservation.entity_id == url,
                MetricObservation.grain == "day",
                MetricObservation.period_start >= min(s for s, _ in windows),
                MetricObservation.period_end <= max(e for _, e in windows),
                # An upper bound on the partition key: only the window's months are read.
                MetricObservation.period_start <= max(e for _, e in windows),
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_start, MetricObservation.id)
        )
    )
    by_day: dict[date, dict[str, MetricObservation]] = defaultdict(dict)
    for o in rows:
        by_day[o.period_start][o.metric_key] = o
    out: list[list[WindowValue]] = []
    for start, end in windows:
        days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        values: list[WindowValue] = []
        for kpi in kpis:
            read = [d for d in days if set(kpi.inputs) <= set(by_day.get(d, {}))]
            if len(read) < len(days):
                value = unavailable(kpi, f"Read for {len(read)} of {len(days)} days.", [], {})
            else:
                found = [(by_day[d][name], source) for d in days for name in kpi.inputs]
                value, _, provisional = evaluate(kpi, found, today)
                value.provisional = provisional
            value.period = (start, end)
            value.data_realm = source.data_realm
            values.append(WindowValue(value, len(read)))
        out.append(values)
    return out
