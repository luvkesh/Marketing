"""Pages that lost search clicks or position, methodology ``page-decline@1`` (backlog 6.10.2).

A page's numbers are the ones Search Console stores per tracked page and day (entity
``page``, backlog 6.3.2), read through ``mos.measurement.pages``: a window has a value
only when every day of it was read, so a day not read yet is never counted as zero and
two windows compared always cover the same number of days. Computed in code, never by a
model:

- the newer window is the newest 28 days the source has page numbers for, the previous
  window the 28 days before it;
- a page is considered when its clicks are known for both windows;
- lost clicks: at least ``MIN_CLICKS`` clicks in the previous window and a change of at
  most ``MAX_CLICK_CHANGE``, change = (after - before) / before;
- lost position: at least ``MIN_IMPRESSIONS`` impressions in the previous window, both
  average positions known, and the newer one at least ``POSITION_DROP`` places worse
  (a larger number), from the positions as shown (one decimal);
- a change that cannot be computed is unavailable with the reason, never 0.

The pages losing most clicks come first; at most ``MAX_DECLINES`` are kept.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.connectors.pages import PAGE_ENTITY
from mos.core.errors import ProblemError
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.pages import kpis_for, page_windows
from mos.measurement.values import MetricValue

METHODOLOGY: Final = "page-decline@1"
WINDOW_DAYS: Final = 28
MIN_CLICKS: Final = 20
MAX_CLICK_CHANGE: Final = Decimal("-0.25")
MIN_IMPRESSIONS: Final = 100
POSITION_DROP: Final = Decimal("2.0")
MAX_DECLINES: Final = 50
CHANGE_PLACES: Final = Decimal("0.0001")
# Search Console's page metrics, and the KPIs read from them, in the order people read them.
METRICS: Final = ("page_clicks", "page_impressions", "page_position_impressions")
CLICKS, IMPRESSIONS, CTR, POSITION = (
    "page_clicks",
    "page_impressions",
    "page_ctr",
    "page_search_position",
)
NO_CLICKS_BEFORE: Final = "no_clicks_before"
POSITION_UNKNOWN: Final = "position_unavailable"
STATEMENT: Final = (
    "Two windows of 28 days from one Search Console account, the newer one ending on the "
    "newest day it has page numbers for. A drop is not evidence of its cause: seasons, "
    "search rankings, campaigns and changes elsewhere move these numbers too."
)


@dataclass(frozen=True)
class Window:
    start: date
    end: date


@dataclass(frozen=True)
class Decline:
    url: str
    clicks_lost: bool
    position_lost: bool
    clicks_before: int
    clicks_after: int
    impressions_before: int | None
    impressions_after: int | None
    position_before: Decimal | None
    position_after: Decimal | None
    # (after - before) / before; None with the reason when it cannot be computed.
    click_change: Decimal | None
    click_change_reason: str | None
    # after - before, in places (positive is worse); None with the reason.
    position_change: Decimal | None
    position_change_reason: str | None
    before: list[MetricValue]
    after: list[MetricValue]


@dataclass(frozen=True)
class Comparison:
    data_source_id: UUID
    realm: str
    current: Window
    previous: Window
    provisional: bool
    # Pages whose clicks are known for both windows.
    considered: int
    # Pages with a day of either window not read (no comparison).
    incomplete: int
    declines: list[Decline]
    notes: list[str] = field(default_factory=list)
    methodology: str = METHODOLOGY


def change_of(after: int, before: int) -> Decimal:
    return (Decimal(after - before) / Decimal(before)).quantize(CHANGE_PLACES, ROUND_HALF_EVEN)


def _number(value: MetricValue) -> Decimal | None:
    return Decimal(value.value) if value.status == "ok" and value.value is not None else None


def _count(value: MetricValue) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def judge(url: str, before: list[MetricValue], after: list[MetricValue]) -> Decline | None:
    """The page's decline from its two windows' values, or None when it did not decline
    (or its clicks are not known for both windows)."""
    old = {v.kpi: v for v in before}
    new = {v.kpi: v for v in after}
    clicks_before, clicks_after = _count(old[CLICKS]), _count(new[CLICKS])
    if clicks_before is None or clicks_after is None:
        return None
    impressions_before, impressions_after = _count(old[IMPRESSIONS]), _count(new[IMPRESSIONS])
    position_before, position_after = _number(old[POSITION]), _number(new[POSITION])

    click_change: Decimal | None = None
    click_reason: str | None = NO_CLICKS_BEFORE
    if clicks_before > 0:
        click_change, click_reason = change_of(clicks_after, clicks_before), None
    position_change: Decimal | None = None
    position_reason: str | None = POSITION_UNKNOWN
    if position_before is not None and position_after is not None:
        position_change, position_reason = position_after - position_before, None

    clicks_lost = (
        click_change is not None
        and clicks_before >= MIN_CLICKS
        and click_change <= MAX_CLICK_CHANGE
    )
    position_lost = (
        position_change is not None
        and (impressions_before or 0) >= MIN_IMPRESSIONS
        and position_change >= POSITION_DROP
    )
    if not (clicks_lost or position_lost):
        return None
    return Decline(
        url=url,
        clicks_lost=clicks_lost,
        position_lost=position_lost,
        clicks_before=clicks_before,
        clicks_after=clicks_after,
        impressions_before=impressions_before,
        impressions_after=impressions_after,
        position_before=position_before,
        position_after=position_after,
        click_change=click_change,
        click_change_reason=click_reason,
        position_change=position_change,
        position_change_reason=position_reason,
        before=before,
        after=after,
    )


def _conditions(brand_id: UUID, realm: str, data_source_id: UUID | None) -> list[Any]:
    newer = aliased(MetricObservation)
    conditions = [
        MetricObservation.brand_id == brand_id,
        MetricObservation.entity_type == PAGE_ENTITY,
        MetricObservation.metric_key == CLICKS,
        MetricObservation.data_realm == realm,
        MetricObservation.grain == "day",
        ~exists().where(newer.supersedes_id == MetricObservation.id),
    ]
    if data_source_id is not None:
        conditions.append(MetricObservation.data_source_id == data_source_id)
    return conditions


async def sources(
    session: AsyncSession, brand_id: UUID, *, realm: str, data_source_id: UUID | None = None
) -> list[DataSource]:
    """The brand's sources with Search Console page numbers in the realm, oldest first."""
    ids = set(
        await session.scalars(
            select(MetricObservation.data_source_id)
            .where(*_conditions(brand_id, realm, data_source_id))
            .distinct()
        )
    )
    if not ids:
        return []
    return list(
        await session.scalars(
            select(DataSource)
            .where(DataSource.id.in_(ids))
            .order_by(DataSource.created_at, DataSource.id)
        )
    )


async def compare(
    session: AsyncSession, brand_id: UUID, source: DataSource, *, today: date
) -> Comparison:
    """The pages of one source that lost clicks or position over its newest 28 days."""
    conditions = [
        *_conditions(brand_id, source.data_realm, source.id),
        MetricObservation.value_status == "present",
    ]
    end = await session.scalar(select(func.max(MetricObservation.period_end)).where(*conditions))
    if end is None:
        raise ProblemError(
            409, "no_page_data", "there are no Search Console page numbers for this brand"
        )
    current = Window(end - timedelta(days=WINDOW_DAYS - 1), end)
    previous = Window(
        current.start - timedelta(days=WINDOW_DAYS), current.start - timedelta(days=1)
    )
    urls: Sequence[str] = list(
        await session.scalars(
            select(MetricObservation.entity_id)
            .where(*conditions, MetricObservation.period_start >= previous.start)
            .distinct()
            .order_by(MetricObservation.entity_id)
        )
    )
    kpis = [k for k in kpis_for(METRICS) if k.key in (CLICKS, IMPRESSIONS, CTR, POSITION)]
    considered = incomplete = 0
    found: list[Decline] = []
    for url in urls:
        before, after = await page_windows(
            session,
            brand_id,
            data_source_id=source.id,
            url=url,
            kpis=kpis,
            windows=[(previous.start, previous.end), (current.start, current.end)],
            today=today,
        )
        values_before = [w.value for w in before]
        values_after = [w.value for w in after]
        clicks = [v for v in values_before + values_after if v.kpi == CLICKS]
        if any(v.status != "ok" for v in clicks):
            incomplete += 1
            continue
        considered += 1
        decline = judge(url, values_before, values_after)
        if decline is not None:
            found.append(decline)
    found.sort(key=lambda d: (d.clicks_after - d.clicks_before, d.url))
    return Comparison(
        data_source_id=source.id,
        realm=source.data_realm,
        current=current,
        previous=previous,
        provisional=end + timedelta(days=source.settlement_days) >= today,
        considered=considered,
        incomplete=incomplete,
        declines=found[:MAX_DECLINES],
        notes=[STATEMENT],
    )
