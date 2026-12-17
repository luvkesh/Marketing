"""A paid campaign's KPI over a run of days (backlog 7.4.3), to judge its decisions.

An ad account's sync stores, per campaign (entity ``ad_campaign``, the platform's campaign
id) and day, its spend, impressions and clicks. A KPI over a run of days comes from the
versioned registry, in code, over the sums of those days (never an average of daily
rates), and names the observations it used. Missing is not zero: a KPI that sums its
inputs is unavailable unless the platform reported every day of the run; a ratio needs at
least one day and says how many it had.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.measurement.engine import unavailable
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import registry
from mos.measurement.service import evaluate
from mos.measurement.values import MetricValue

CAMPAIGN_ENTITY = "ad_campaign"


@dataclass(frozen=True)
class CampaignValue:
    value: MetricValue
    # Days of the run the platform reported on, and the run's length.
    days_reported: int
    days: int
    observation_ids: list[UUID]


async def campaign_kpi(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    campaign_ref: str,
    kpi_key: str,
    first: date,
    last: date,
    today: date,
) -> CampaignValue:
    """The KPI over the campaign's days ``first``..``last`` (inclusive)."""
    kpi = registry().get(kpi_key)
    if kpi is None:
        raise LookupError(kpi_key)
    days = (last - first).days + 1
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id or days < 1:
        reason = "The ad account's numbers are not stored here."
        return CampaignValue(unavailable(kpi, reason, [], {}), 0, max(days, 0), [])
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.entity_type == CAMPAIGN_ENTITY,
                MetricObservation.entity_id == campaign_ref,
                MetricObservation.metric_key.in_(list(kpi.inputs)),
                MetricObservation.period_start >= first,
                MetricObservation.period_end <= last,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_start, MetricObservation.metric_key)
        )
    )
    reported = len({o.period_start for o in rows})
    missing = sorted(set(kpi.inputs) - {o.metric_key for o in rows})
    if missing:
        reason = (
            f"The platform reported no {', '.join(missing)} for these days."
            if rows
            else "The platform reported nothing for these days."
        )
        value = unavailable(kpi, reason, [], {})
        used: list[UUID] = []
    elif kpi.aggregation == "sum" and reported < days:
        value = unavailable(
            kpi,
            f"The platform reported {reported} of the {days} days; a sum needs them all.",
            [],
            {},
        )
        used = []
    else:
        value, used, provisional = evaluate(kpi, [(o, source) for o in rows], today)
        value.provisional = provisional
        if reported < days:
            value.notes.append(f"The platform reported {reported} of the {days} days.")
    value.period = (first, last)
    value.data_realm = source.data_realm
    if not value.provisional and value.status == "ok":
        # Settled only once every day of the run is past the source's settlement window.
        value.provisional = last + timedelta(days=source.settlement_days) >= today
    return CampaignValue(value, reported, days, sorted(used))


# What an ad account's sync stores per campaign and day (the twins and connectors).
CAMPAIGN_METRICS = frozenset({"spend", "impressions", "clicks"})


def campaign_kpis() -> list[str]:
    """Registry KPIs that a campaign's own numbers give, so a decision about it can be
    judged on them (``campaign_kpi``)."""
    return sorted(
        k.key for k in registry().latest() if k.inputs and set(k.inputs) <= CAMPAIGN_METRICS
    )
