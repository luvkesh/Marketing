"""Rising Search Console queries, methodology ``search-trend@1`` (backlog 6.9.1).

A trend compares the impressions a query got in the newest 7 days the source has query rows
for with the 7 days before, from the stored observations (``query_impressions`` and
``query_clicks``, entity ``search_query``), in code: never from a model.

Search Console lists each day's top 1,000 queries by clicks and never anonymized ones
(``mos.connectors.search_console``), so a query that is not listed on a day may still have
had impressions: not listed is not zero. Hence:

- both windows need query rows from the source on every day, or there is no comparison
  (409 ``not_enough_days``);
- a query is considered only when it is listed on all 7 days of the newer window with at
  least ``MIN_IMPRESSIONS`` impressions there, and is not branded (the brand's own search
  terms; without terms every query is considered, and the result says so);
- rising: listed on all 7 days of the previous window too, and its impressions grew by at
  least ``MIN_GROWTH``: growth = (current - previous) / previous;
- emerging: listed on none of the previous 7 days; how much it grew is unavailable
  (``not_listed_before``), never computed from a zero;
- listed on some days of the previous window only: that total is incomplete, so no growth
  can be computed and the query is not a signal (counted in ``partial``).

The strongest ``MAX_SIGNALS`` by impressions in the newer window are kept.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import and_, distinct, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.core.errors import ProblemError
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.search_queries import (
    CLICKS,
    IMPRESSIONS,
    QUERY_ENTITY,
    WEIGHTED,
    active_terms,
    brand_pattern,
    is_branded,
)

METHODOLOGY: Final = "search-trend@1"
WINDOW_DAYS: Final = 7
MIN_IMPRESSIONS: Final = 100
MIN_GROWTH: Final = Decimal("0.5")
MAX_SIGNALS: Final = 20
GROWTH_PLACES: Final = Decimal("0.0001")
NOT_LISTED: Final = "not_listed_before"
LISTED_ONLY: Final = (
    "Search Console lists a day's top 1,000 queries by clicks and never anonymized ones, so a "
    "query not listed before is not counted as zero: how much it grew is unavailable."
)
NO_TERMS: Final = (
    "The brand has no search terms, so its own branded searches are not told apart and "
    "may be listed."
)

Kind = Literal["rising", "emerging"]


@dataclass(frozen=True)
class Window:
    start: date
    end: date

    def __contains__(self, day: object) -> bool:
        return isinstance(day, date) and self.start <= day <= self.end


@dataclass(frozen=True)
class Trend:
    term: str
    kind: Kind
    current_value: int
    current_days: int
    # None: not listed in the previous window (not zero).
    previous_value: int | None
    previous_days: int
    growth: Decimal | None
    growth_reason: str | None
    detail: dict[str, Any]


@dataclass(frozen=True)
class Comparison:
    data_source_id: UUID
    realm: str
    current: Window
    previous: Window
    provisional: bool
    # Queries listed on every day of the newer window with enough impressions, not branded.
    considered: int
    # Of those, listed on only some days of the previous window (no growth computable).
    partial: int
    trends: list[Trend]
    notes: list[str] = field(default_factory=list)
    methodology: str = METHODOLOGY


def growth_of(current: int, previous: int) -> Decimal:
    return (Decimal(current - previous) / Decimal(previous)).quantize(
        GROWTH_PLACES, ROUND_HALF_EVEN
    )


def position_of(weighted: Decimal, impressions: Decimal) -> str | None:
    """Average position, impression-weighted (as ``search_query_position`` computes it), one
    place; None without impressions."""
    if not impressions:
        return None
    return str((Decimal(weighted) / Decimal(impressions)).quantize(Decimal("0.1"), ROUND_HALF_UP))


def _conditions(brand_id: UUID, realm: str, data_source_id: UUID | None) -> list[Any]:
    newer = aliased(MetricObservation)
    conditions = [
        MetricObservation.brand_id == brand_id,
        MetricObservation.entity_type == QUERY_ENTITY,
        MetricObservation.metric_key.in_((CLICKS, IMPRESSIONS, WEIGHTED)),
        MetricObservation.data_realm == realm,
        MetricObservation.value_status == "present",
        ~exists().where(newer.supersedes_id == MetricObservation.id),
    ]
    if data_source_id is not None:
        conditions.append(MetricObservation.data_source_id == data_source_id)
    return conditions


async def _source(
    session: AsyncSession, conditions: Sequence[Any], data_source_id: UUID | None
) -> DataSource:
    ids = list(
        await session.scalars(
            select(MetricObservation.data_source_id).where(*conditions).distinct().limit(2)
        )
    )
    if not ids:
        raise ProblemError(
            409, "no_query_data", "there are no Search Console query rows for this brand"
        )
    if len(ids) > 1 and data_source_id is None:
        raise ProblemError(
            409,
            "ambiguous_sources",
            "several sources report this brand's queries: choose one source",
        )
    source = await session.get(DataSource, ids[0])
    assert source is not None  # noqa: S101 (observations reference their source)
    return source


async def compare(
    session: AsyncSession,
    brand_id: UUID,
    *,
    today: date,
    realm: str = "live",
    data_source_id: UUID | None = None,
    end: date | None = None,
) -> Comparison:
    """The brand's rising and emerging queries over the newest two complete weeks (or the
    two weeks ending at ``end``) of one source."""
    conditions = _conditions(brand_id, realm, data_source_id)
    source = await _source(session, conditions, data_source_id)
    conditions.append(MetricObservation.data_source_id == source.id)
    if end is None:
        end = await session.scalar(
            select(func.max(MetricObservation.period_end)).where(*conditions)
        )
        assert end is not None  # noqa: S101 (the source has rows)
    current = Window(end - timedelta(days=WINDOW_DAYS - 1), end)
    previous = Window(
        current.start - timedelta(days=WINDOW_DAYS), current.start - timedelta(days=1)
    )
    conditions += [
        MetricObservation.period_start >= previous.start,
        MetricObservation.period_end <= current.end,
        # An upper bound on the partition key: only the window's months are read.
        MetricObservation.period_start <= current.end,
    ]
    days = set(
        await session.scalars(select(MetricObservation.period_start).where(*conditions).distinct())
    )
    have = {
        "current": sum(1 for d in days if d in current),
        "previous": sum(1 for d in days if d in previous),
    }
    if min(have.values()) < WINDOW_DAYS:
        raise ProblemError(
            409,
            "not_enough_days",
            f"a trend needs query rows on each of the {2 * WINDOW_DAYS} days from "
            f"{previous.start} to {current.end}",
            {**have, "needed": WINDOW_DAYS},
        )

    in_current = MetricObservation.period_start >= current.start
    in_previous = MetricObservation.period_start <= previous.end
    is_impressions = MetricObservation.metric_key == IMPRESSIONS
    is_clicks = MetricObservation.metric_key == CLICKS
    is_weighted = MetricObservation.metric_key == WEIGHTED

    def total(metric: Any, window: Any) -> Any:
        return func.coalesce(func.sum(MetricObservation.value).filter(and_(metric, window)), 0)

    def listed(window: Any) -> Any:
        return func.count(distinct(MetricObservation.period_start)).filter(
            and_(is_impressions, window)
        )

    rows = (
        await session.execute(
            select(
                MetricObservation.entity_id,
                total(is_impressions, in_current),
                total(is_clicks, in_current),
                listed(in_current),
                total(is_impressions, in_previous),
                total(is_clicks, in_previous),
                listed(in_previous),
                total(is_weighted, in_current),
                total(is_weighted, in_previous),
            )
            .where(*conditions)
            .group_by(MetricObservation.entity_id)
            .having(
                and_(
                    listed(in_current) == WINDOW_DAYS,
                    total(is_impressions, in_current) >= MIN_IMPRESSIONS,
                )
            )
        )
    ).all()

    pattern = brand_pattern([t.term for t in await active_terms(session, brand_id)])
    considered = partial = 0
    trends: list[Trend] = []
    for (
        term,
        impressions,
        clicks,
        days_now,
        before,
        clicks_before,
        days_before,
        weighted,
        weighted_before,
    ) in rows:
        if pattern is not None and is_branded(term, pattern):
            continue
        considered += 1
        now_value, now_clicks = int(impressions), int(clicks)
        now = {"clicks": now_clicks, "position": position_of(weighted, impressions)}
        if days_before == WINDOW_DAYS and before > 0:
            growth = growth_of(now_value, int(before))
            if growth < MIN_GROWTH:
                continue
            trends.append(
                Trend(
                    term,
                    "rising",
                    now_value,
                    int(days_now),
                    int(before),
                    int(days_before),
                    growth,
                    None,
                    {
                        "current": now,
                        "previous": {
                            "clicks": int(clicks_before),
                            "position": position_of(weighted_before, before),
                        },
                    },
                )
            )
        elif days_before == 0:
            trends.append(
                Trend(
                    term,
                    "emerging",
                    now_value,
                    int(days_now),
                    None,
                    0,
                    None,
                    NOT_LISTED,
                    {"current": now, "previous": {"clicks": None, "position": None}},
                )
            )
        else:
            partial += 1
    trends.sort(key=lambda t: (-t.current_value, t.term))
    notes = [LISTED_ONLY]
    if pattern is None:
        notes.append(NO_TERMS)
    return Comparison(
        data_source_id=source.id,
        realm=realm,
        current=current,
        previous=previous,
        provisional=end + timedelta(days=source.settlement_days) >= today,
        considered=considered,
        partial=partial,
        trends=trends[:MAX_SIGNALS],
        notes=notes,
    )
