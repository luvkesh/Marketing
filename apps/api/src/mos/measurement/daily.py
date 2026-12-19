"""A count per channel and day, as the platforms reported it (backlog H.4.1, the budget
planner's history).

Only current observations of one day (``grain`` day, nothing a later read superseded) of the
brand's sources in one realm count. A day's value for a channel is the sum of its account
totals (no entity) when the platform reported any, else the sum of its per-campaign rows, so
a day is never counted twice. A day with no observation is absent, never zero.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.measurement.models import MetricObservation

# The counts a plan may forecast.
COUNTS = ("clicks", "conversions", "impressions")


async def by_channel(
    session: AsyncSession,
    brand_id: UUID,
    metric_key: str,
    first: date,
    last: date,
    *,
    realm: str = "live",
    channels: list[str] | None = None,
) -> dict[str, dict[date, Decimal]]:
    """``{channel: {day: value}}`` for ``first..last`` (inclusive)."""
    if metric_key not in COUNTS:
        raise LookupError(metric_key)
    newer = aliased(MetricObservation)
    stmt = select(MetricObservation).where(
        MetricObservation.brand_id == brand_id,
        MetricObservation.metric_key == metric_key,
        MetricObservation.data_realm == realm,
        MetricObservation.grain == "day",
        MetricObservation.period_start >= first,
        MetricObservation.period_end <= last,
        # An upper bound on the partition key: only the window's months are read.
        MetricObservation.period_start <= last,
        MetricObservation.channel.is_not(None),
        MetricObservation.value.is_not(None),
        ~exists().where(newer.supersedes_id == MetricObservation.id),
    )
    if channels is not None:
        stmt = stmt.where(MetricObservation.channel.in_(channels))
    totals: dict[tuple[str, date], Decimal] = defaultdict(Decimal)
    campaigns: dict[tuple[str, date], Decimal] = defaultdict(Decimal)
    for obs in await session.scalars(stmt):
        key = (str(obs.channel), obs.period_start)
        assert obs.value is not None  # noqa: S101 (filtered above)
        if obs.entity_type is None:
            totals[key] += obs.value
        else:
            campaigns[key] += obs.value
    out: dict[str, dict[date, Decimal]] = defaultdict(dict)
    for (channel, day), value in campaigns.items():
        out[channel][day] = value
    for (channel, day), value in totals.items():
        out[channel][day] = value
    return dict(out)
