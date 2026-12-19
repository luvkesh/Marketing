"""Queries two of the site's pages compete for, and queries no page fits, methodology
``query-page@1`` (backlog 6.10.3).

From the Search Console rows per query and page that measurement stores (entity
``search_query_page``, metrics ``query_page_*``), over the newest 28 days of one source, in
code: never from a model.

Search Console lists each day's top 1,000 query and page pairs by clicks, never anonymized
queries, and may drop rows when grouping by query and page, so a pair not listed on a day may
still have been shown: not listed is not zero. Totals are of listed rows only ("at least"),
and the window needs rows on every one of its days (409 ``not_enough_days``).

- A query is considered when its listed pairs have at least ``MIN_IMPRESSIONS`` impressions
  in the window and it is not branded (the brand's own search terms; without terms every
  query is considered, and the result says so).
- A page competes for a query when it has at least ``MIN_SHARE`` of the query's listed
  impressions, at least ``MIN_PAGE_IMPRESSIONS`` of them, and an average position of
  ``COMPETE_POSITION`` or better. Two or more competing pages: ``overlap``.
- No listed page has an average position of ``GAP_POSITION`` or better (the first two pages
  of results): ``gap``, the query has impressions but no page that fits it.

Each kind keeps the ``MAX_EACH`` queries with most impressions.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import distinct, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.core.errors import ProblemError
from mos.measurement.engine import InputRow, calculate
from mos.measurement.models import DataSource, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.search_queries import active_terms, brand_pattern, is_branded
from mos.measurement.values import MetricValue

METHODOLOGY: Final = "query-page@1"
ENTITY: Final = "search_query_page"
CLICKS, IMPRESSIONS, WEIGHTED = (
    "query_page_clicks",
    "query_page_impressions",
    "query_page_position_impressions",
)
KPIS: Final = ("query_page_clicks", "query_page_impressions", "query_page_position")
WINDOW_DAYS: Final = 28
MIN_IMPRESSIONS: Final = 100
MIN_SHARE: Final = Decimal("0.2")
MIN_PAGE_IMPRESSIONS: Final = 20
COMPETE_POSITION: Final = Decimal("20.0")
GAP_POSITION: Final = Decimal("20.0")
MAX_EACH: Final = 25
SHARE_PLACES: Final = Decimal("0.0001")
LISTED_ONLY: Final = (
    "Search Console lists a day's top 1,000 query and page pairs by clicks, never anonymized "
    "queries, and drops some rows when grouping by query and page: these are the listed "
    "rows only, so the totals are at least these numbers, and a page not listed is not "
    "counted as zero."
)
NO_TERMS: Final = (
    "The brand has no search terms, so its own branded searches are not told apart and "
    "may be listed."
)

Kind = Literal["overlap", "gap"]


@dataclass(frozen=True)
class Window:
    start: date
    end: date


@dataclass(frozen=True)
class PageShare:
    url: str
    # Days of the window the pair was listed.
    days: int
    values: list[MetricValue]
    # The page's part of the query's listed impressions, 4 places.
    share: Decimal
    competes: bool


@dataclass(frozen=True)
class Overlap:
    query: str
    kind: Kind
    impressions: int
    clicks: int
    # The best average position of a listed page; None when none is known.
    best_position: Decimal | None
    totals: list[MetricValue]
    pages: list[PageShare]


@dataclass(frozen=True)
class Comparison:
    data_source_id: UUID
    realm: str
    window: Window
    provisional: bool
    considered: int
    overlaps: list[Overlap]
    notes: list[str] = field(default_factory=list)
    methodology: str = METHODOLOGY


def _kpis() -> list[KpiDefinition]:
    reg = registry()
    found = [reg.get(k) for k in KPIS]
    if any(k is None for k in found):  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(KPIS)
    return [k for k in found if k is not None]


def _values(rows: list[InputRow], window: Window, realm: str, days: int) -> list[MetricValue]:
    out = []
    for kpi in _kpis():
        value = calculate(kpi, rows)
        value.period = (window.start, window.end)
        value.data_realm = realm
        value.rows = days
        out.append(value)
    return out


def _position(values: list[MetricValue]) -> Decimal | None:
    (position,) = [v for v in values if v.kpi == "query_page_position"]
    return Decimal(position.value) if position.status == "ok" and position.value else None


def share_of(part: int, whole: int) -> Decimal:
    return (Decimal(part) / Decimal(whole)).quantize(SHARE_PLACES, ROUND_HALF_EVEN)


@dataclass(frozen=True)
class _Pair:
    url: str
    clicks: int
    impressions: int
    weighted: Decimal
    days: int


def judge(
    query: str, pairs: list[_Pair], window: Window, realm: str, days_read: int
) -> Overlap | None:
    """The query's overlap or gap from its listed pages, or None when it is neither."""
    impressions = sum(p.impressions for p in pairs)
    if impressions < MIN_IMPRESSIONS:
        return None
    pages: list[PageShare] = []
    for pair in sorted(pairs, key=lambda p: (-p.impressions, p.url)):
        row = InputRow(
            {CLICKS: pair.clicks, IMPRESSIONS: pair.impressions, WEIGHTED: pair.weighted},
            channel="organic_search",
            period=(window.start, window.end),
        )
        values = _values([row], window, realm, pair.days)
        position = _position(values)
        share = share_of(pair.impressions, impressions)
        competes = (
            share >= MIN_SHARE
            and pair.impressions >= MIN_PAGE_IMPRESSIONS
            and position is not None
            and position <= COMPETE_POSITION
        )
        pages.append(PageShare(pair.url, pair.days, values, share, competes))
    known = [p for p in (_position(pg.values) for pg in pages) if p is not None]
    best = min(known) if known else None
    kind: Kind
    if sum(1 for p in pages if p.competes) >= 2:
        kind = "overlap"
    elif best is not None and best > GAP_POSITION:
        kind = "gap"
    else:
        return None
    rows = [
        InputRow(
            {CLICKS: p.clicks, IMPRESSIONS: p.impressions, WEIGHTED: p.weighted},
            channel="organic_search",
            period=(window.start, window.end),
        )
        for p in pairs
    ]
    return Overlap(
        query=query,
        kind=kind,
        impressions=impressions,
        clicks=sum(p.clicks for p in pairs),
        best_position=best,
        totals=_values(rows, window, realm, days_read),
        pages=pages,
    )


def _conditions(source: DataSource) -> list[Any]:
    newer = aliased(MetricObservation)
    return [
        MetricObservation.brand_id == source.brand_id,
        MetricObservation.data_source_id == source.id,
        MetricObservation.entity_type == ENTITY,
        MetricObservation.metric_key.in_((CLICKS, IMPRESSIONS, WEIGHTED)),
        MetricObservation.data_realm == source.data_realm,
        MetricObservation.value_status == "present",
        ~exists().where(newer.supersedes_id == MetricObservation.id),
    ]


async def sources(
    session: AsyncSession, brand_id: UUID, *, realm: str, data_source_id: UUID | None = None
) -> list[DataSource]:
    """The brand's sources with query and page rows in the realm, oldest first."""
    query = select(MetricObservation.data_source_id).where(
        MetricObservation.brand_id == brand_id,
        MetricObservation.entity_type == ENTITY,
        MetricObservation.metric_key == IMPRESSIONS,
        MetricObservation.data_realm == realm,
    )
    if data_source_id is not None:
        query = query.where(MetricObservation.data_source_id == data_source_id)
    ids = set(await session.scalars(query.distinct()))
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
    session: AsyncSession, source: DataSource, *, today: date, terms: list[str] | None = None
) -> Comparison:
    """The queries of one source with competing pages or no fitting page, newest 28 days."""
    conditions = _conditions(source)
    end = await session.scalar(select(func.max(MetricObservation.period_end)).where(*conditions))
    if end is None:
        raise ProblemError(
            409, "no_query_page_data", "there are no Search Console query and page rows"
        )
    window = Window(end - timedelta(days=WINDOW_DAYS - 1), end)
    conditions += [
        MetricObservation.period_start >= window.start,
        MetricObservation.period_end <= window.end,
    ]
    days_read = int(
        await session.scalar(
            select(func.count(distinct(MetricObservation.period_start))).where(*conditions)
        )
        or 0
    )
    if days_read < WINDOW_DAYS:
        raise ProblemError(
            409,
            "not_enough_days",
            f"this needs query and page rows on each of the {WINDOW_DAYS} days from "
            f"{window.start} to {window.end}",
            {"days": days_read, "needed": WINDOW_DAYS},
        )

    def total(metric: str) -> Any:
        return func.coalesce(
            func.sum(MetricObservation.value).filter(MetricObservation.metric_key == metric), 0
        )

    query_text = MetricObservation.dimensions["query"].astext
    page_text = MetricObservation.dimensions["page"].astext
    rows = (
        await session.execute(
            select(
                query_text,
                page_text,
                total(CLICKS),
                total(IMPRESSIONS),
                total(WEIGHTED),
                func.count(distinct(MetricObservation.period_start)),
            )
            .where(*conditions)
            .group_by(MetricObservation.entity_id, query_text, page_text)
            .order_by(query_text, page_text)
        )
    ).all()
    by_query: dict[str, list[_Pair]] = defaultdict(list)
    for query, page, clicks, impressions, weighted, days in rows:
        by_query[str(query)].append(
            _Pair(str(page), int(clicks), int(impressions), Decimal(weighted), int(days))
        )
    if terms is None:
        terms = [t.term for t in await active_terms(session, source.brand_id)]
    pattern = brand_pattern(terms)
    considered = 0
    found: list[Overlap] = []
    for query, pairs in by_query.items():
        if pattern is not None and is_branded(query, pattern):
            continue
        if sum(p.impressions for p in pairs) >= MIN_IMPRESSIONS:
            considered += 1
        overlap = judge(query, pairs, window, source.data_realm, days_read)
        if overlap is not None:
            found.append(overlap)
    found.sort(key=lambda o: (-o.impressions, o.query))
    kept = [o for o in found if o.kind == "overlap"][:MAX_EACH]
    kept += [o for o in found if o.kind == "gap"][:MAX_EACH]
    notes = [LISTED_ONLY]
    if pattern is None:
        notes.append(NO_TERMS)
    return Comparison(
        data_source_id=source.id,
        realm=source.data_realm,
        window=window,
        provisional=end + timedelta(days=source.settlement_days) >= today,
        considered=considered,
        overlaps=kept,
        notes=notes,
    )
