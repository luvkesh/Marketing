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
from decimal import Decimal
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
                # An upper bound on the partition key: only the window's months are read.
                MetricObservation.period_start <= last,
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


@dataclass(frozen=True)
class CampaignTotal:
    """A count the platform reported for a campaign, summed over the days it reported.

    ``value`` is None (never 0) when no day of the run reported it; ``days_reported`` of
    ``days`` says how complete the sum is (a sum over fewer days is a lower bound)."""

    metric_key: str
    value: int | None
    reason: str | None
    days_reported: int
    days: int
    observation_ids: list[UUID]


async def campaign_totals(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    campaign_ref: str,
    metric_keys: tuple[str, ...],
    first: date,
    last: date,
) -> dict[str, CampaignTotal]:
    """Each count over the campaign's days ``first``..``last`` (inclusive), as reported."""
    days = max((last - first).days + 1, 0)
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id or days < 1:
        reason = (
            "No full day of the campaign has passed yet."
            if source is not None and days < 1
            else "The ad account's numbers are not stored here."
        )
        return {k: CampaignTotal(k, None, reason, 0, days, []) for k in metric_keys}
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.entity_type == CAMPAIGN_ENTITY,
                MetricObservation.entity_id == campaign_ref,
                MetricObservation.metric_key.in_(list(metric_keys)),
                MetricObservation.value_status == "present",
                MetricObservation.period_start >= first,
                MetricObservation.period_end <= last,
                # An upper bound on the partition key: only the window's months are read.
                MetricObservation.period_start <= last,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_start, MetricObservation.metric_key)
        )
    )
    out: dict[str, CampaignTotal] = {}
    for key in metric_keys:
        mine = [o for o in rows if o.metric_key == key and o.value is not None]
        if not mine:
            why = f"The platform reported no {key} for this campaign's {days} days."
            out[key] = CampaignTotal(key, None, why, 0, days, [])
            continue
        total = sum((o.value for o in mine if o.value is not None), Decimal(0))
        reported = len({o.period_start for o in mine})
        note = None if reported == days else f"Reported for {reported} of the {days} days."
        out[key] = CampaignTotal(key, int(total), note, reported, days, sorted(o.id for o in mine))
    return out
