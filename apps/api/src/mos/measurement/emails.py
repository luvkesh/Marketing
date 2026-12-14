"""The numbers of one email campaign (backlog 6.5.6).

An email provider's sync stores, per campaign (entity ``email_campaign``, the campaign's
id as the provider tags messages with it) and day, how many messages it took, delivered,
bounced and had complaints about, as its events report them. A campaign's rates come from
the versioned registry, in code, over the sums of its days (never an average of daily
rates), and every value traces to the observations it used and the stored provider
responses they came from. Opens and clicks are not measured.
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

CAMPAIGN_ENTITY = "email_campaign"
CAMPAIGN_KPIS = (
    "email_delivery_rate",
    "email_bounce_rate",
    "email_soft_bounce_rate",
    "email_complaint_rate",
)


@dataclass(frozen=True)
class CampaignNumbers:
    values: list[MetricValue]
    # The last day the provider reported on, when it reported any.
    as_of: date | None
    observations: list[MetricObservation]
    runs: list[SyncRun]
    source: DataSource | None


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


def none_read(reason: str, source: DataSource | None = None) -> CampaignNumbers:
    """Every number unavailable, saying why."""
    return CampaignNumbers(
        [unavailable(_kpi(k), reason, [], {}) for k in CAMPAIGN_KPIS], None, [], [], source
    )


async def campaign_numbers(
    session: AsyncSession,
    brand_id: UUID,
    *,
    data_source_id: UUID,
    campaign_ref: str,
    today: date,
) -> CampaignNumbers:
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return none_read("The provider account's numbers are not stored here.")
    newer = aliased(MetricObservation)
    rows = list(
        await session.scalars(
            select(MetricObservation)
            .where(
                MetricObservation.brand_id == brand_id,
                MetricObservation.data_source_id == source.id,
                MetricObservation.entity_type == CAMPAIGN_ENTITY,
                MetricObservation.entity_id == campaign_ref,
                ~exists().where(newer.supersedes_id == MetricObservation.id),
            )
            .order_by(MetricObservation.period_start, MetricObservation.metric_key)
        )
    )
    if not rows:
        return none_read("The provider has not reported on this campaign yet.", source)
    values: list[MetricValue] = []
    used_ids: set[UUID] = set()
    period = (min(o.period_start for o in rows), max(o.period_end for o in rows))
    for key in CAMPAIGN_KPIS:
        kpi = _kpi(key)
        found = [(o, source) for o in rows if o.metric_key in kpi.inputs]
        missing = sorted(set(kpi.inputs) - {o.metric_key for o, _ in found})
        if missing:
            value = unavailable(kpi, f"The provider does not report {', '.join(missing)}.", [], {})
            provisional = False
        else:
            value, used, provisional = evaluate(kpi, found, today)
            used_ids.update(used)
        value.period = period
        value.data_realm = source.data_realm
        value.provisional = provisional
        values.append(value)
    used_rows = [o for o in rows if o.id in used_ids]
    run_ids = sorted({o.sync_run_id for o in used_rows})
    runs = list(
        await session.scalars(
            select(SyncRun).where(SyncRun.id.in_(run_ids)).order_by(SyncRun.started_at)
        )
    )
    return CampaignNumbers(values, period[1], used_rows, runs, source)
