"""What each platform reports about its own conversions (backlog 7.6.2, P7 exit 4).

Ad and social platforms count the conversions they attribute to themselves, each by its own
rules and windows, so two platforms often both claim the same order. Their account-level
figures (not per campaign, which would count a day twice) are kept
per platform (channel), each computed with the registry's ``platform_conversions`` and
``platform_attributed_revenue`` KPIs over that channel's observations alone, classified as
the platform measured them and labelled ``platform_reported``. There is no total: the
engine refuses to add platform-reported inputs across channels (``registry.PLATFORM_REPORTED``),
and first-party totals come only from the brand's own orders (``mos.commerce``).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import registry
from mos.measurement.service import _current_observations, _evaluate
from mos.measurement.values import MetricValue

KPIS = ("platform_conversions", "platform_attributed_revenue")
LABEL = "platform_reported"


@dataclass(frozen=True)
class PlatformFigures:
    channel: str
    conversions: MetricValue
    revenue: MetricValue
    provisional: bool
    label: str = LABEL


async def by_platform(
    session: AsyncSession,
    brand_id: UUID,
    start: date,
    end: date,
    *,
    realm: str = "live",
    today: date | None = None,
) -> list[PlatformFigures]:
    """Per channel with any conversions or attributed revenue in ``start..end`` (days,
    inclusive), each figure on its own."""
    reg = registry()
    found = await _current_observations(
        session,
        brand_id,
        ["conversions", "attributed_revenue"],
        start,
        end,
        realm,
        None,
        None,
    )
    per_channel: dict[str, list[tuple[MetricObservation, DataSource]]] = defaultdict(list)
    for obs, source in found:
        # Account totals only: a platform's per-campaign rows would count its days twice.
        if obs.entity_type is not None:
            continue
        per_channel[obs.channel or "unknown"].append((obs, source))
    out = []
    for channel in sorted(per_channel):
        values: list[MetricValue] = []
        provisional = False
        for key in KPIS:
            kpi = reg.get(key)
            assert kpi is not None  # noqa: S101 - shipped with the registry
            rows = [(o, s) for o, s in per_channel[channel] if o.metric_key in kpi.inputs]
            value, _, late = _evaluate(kpi, rows, {"label": LABEL}, today)
            provisional = provisional or late
            values.append(value)
        out.append(PlatformFigures(channel, values[0], values[1], provisional))
    return out
