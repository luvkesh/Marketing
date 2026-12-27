"""The results overview (Reach and Results review, idea 1): a brand's key numbers for the last
``days`` full days against the ``days`` before, method ``overview@1``.

Which numbers: the KPIs the brand's active objectives target come first and are always
shown (an unavailable one says why); then ``DEFAULT_KPIS`` in order (sales first, from the
daily readings of the brand's orders), only those with a value
in either period, up to ``MAX_KPIS`` in all. Money numbers that come from the brand's own
orders (``MONEY_KPIS``) and KPIs that need a context (an attribution model) are left to the
Money page, which works them out from orders and spend. Common KPIs that are never added
across channels (reach, engagement per impression) are left out too: the overview is over
every channel.

Every value comes from ``measurement.kpi_total``, read-only (nothing is stored or audited),
in one data realm; the change is ``measurement.comparison.change``. Days are the brand's:
the last full day is yesterday in its time zone.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.measurement import comparison
from mos.measurement import service as measurement
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.values import MetricValue
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.tenancy.models import Brand

METHOD: Final = "overview@1"
WINDOWS: Final = (7, 30, 90)
MAX_KPIS: Final = 8
DEFAULT_KPIS: Final = (
    # Sales from the brand's own orders, read from their daily readings (mos.measurement.orders).
    "first_party_revenue",
    "impressions",
    "ctr",
    "sessions",
    "engaged_sessions",
    "conversion_rate",
    "qualified_leads",
    "gsc_clicks_non_brand",
    "cpc",
)
# Worked out from the brand's own orders and ad spend on the Money page, not from readings.
MONEY_KPIS: Final = frozenset(
    {
        "ad_spend",
        "ai_cost",
        "cac",
        "contribution_after_ad_spend",
        "first_party_roas",
        "mer",
    }
)


@dataclass(frozen=True)
class Item:
    kpi: KpiDefinition
    targeted: bool
    now: MetricValue
    before: MetricValue
    change: comparison.Change
    days_with_data: int


@dataclass(frozen=True)
class Overview:
    periods: comparison.Periods
    time_zone: str
    realm: str
    items: list[Item]
    # Objective KPIs left out because the Money page shows them.
    on_money_page: list[str]
    notes: list[str]


def yesterday(time_zone: str, now: datetime) -> date:
    try:
        zone = ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return now.astimezone(zone).date() - timedelta(days=1)


async def _targeted(session: AsyncSession, brand_id: UUID) -> list[str]:
    ids = list(
        await session.scalars(
            select(BusinessObjective.id)
            .where(BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active")
            .order_by(BusinessObjective.created_at, BusinessObjective.id)
        )
    )
    targets = await objectives.targets_for(session, ids)
    seen: list[str] = []
    for i in ids:
        for t in targets[i]:
            if t.kpi_key not in seen:
                seen.append(t.kpi_key)
    return seen


def _usable(key: str) -> KpiDefinition | None:
    kpi = registry().get(key)
    if kpi is None or kpi.requires_context or key in MONEY_KPIS:
        return None
    return kpi


async def overview(
    session: AsyncSession,
    brand_id: UUID,
    *,
    days: int,
    now: datetime,
    realm: Literal["live", "demo", "test"] = "live",
    last_day: date | None = None,
) -> Overview:
    zone = await session.scalar(select(Brand.timezone).where(Brand.id == brand_id)) or "UTC"
    span = comparison.periods(days, last_day or yesterday(zone, now))
    targeted = await _targeted(session, brand_id)
    on_money = [k for k in targeted if k in MONEY_KPIS]
    wanted: list[tuple[str, bool]] = [(k, True) for k in targeted if _usable(k)]
    # The overview is over every channel: a common KPI that is never added across channels
    # would only say so, so it is left out (an objective's is kept, with that reason).
    wanted += [
        (k, False)
        for k in DEFAULT_KPIS
        if k not in targeted and (kpi := _usable(k)) is not None and kpi.cross_channel_sum_allowed
    ]

    items: list[Item] = []
    for key, is_target in wanted:
        if len(items) >= MAX_KPIS:
            break
        kpi = _usable(key)
        assert kpi is not None  # noqa: S101 - filtered above
        current = await measurement.kpi_total(
            session,
            brand_id,
            kpi_key=key,
            period_start=span.first,
            period_end=span.last,
            realm=realm,
        )
        before = await measurement.kpi_total(
            session,
            brand_id,
            kpi_key=key,
            period_start=span.before_first,
            period_end=span.before_last,
            realm=realm,
        )
        has_value = current.value.status == "ok" or before.value.status == "ok"
        if not is_target and not has_value:
            continue
        moved = comparison.change(current.value, before.value, kpi.direction)
        items.append(
            Item(kpi, is_target, current.value, before.value, moved, current.days_with_data)
        )

    notes = [
        f"The last {days} full days in the brand's time zone ({zone}), against the {days} "
        "days before.",
        "Partial days are not counted: today is left out.",
    ]
    return Overview(span, zone, realm, items, on_money, notes)
