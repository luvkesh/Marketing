"""Search Console queries: a brand's search terms and per-query reports (backlog 3.1.6).

A report sums the per-query observations the Search Console connector stores
(``query_clicks``, ``query_impressions``, ``query_position_impressions``, entity
``search_query``) over a period, in code: never from a model. A query is branded when it
contains one of the brand's terms as whole words, after case folding; the rule is code and
the terms are kept on the report, so a report says how it classified its queries.

Only the queries Search Console lists are counted (its top queries by clicks each day, no
anonymized queries), so a report's totals are lower than the property's clicks and
impressions. Without terms, the branded and non-branded parts are unavailable, not zero.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import distinct, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement.models import DataSource, MetricObservation, SearchQueryReport, SearchTerm

QUERY_ENTITY = "search_query"
CLICKS, IMPRESSIONS, WEIGHTED = "query_clicks", "query_impressions", "query_position_impressions"
METRICS = (CLICKS, IMPRESSIONS, WEIGHTED)
MAX_TERMS = 50
MAX_PERIOD_DAYS = 366
# The queries a report lists; its totals cover every listed query.
TOP_QUERIES = 200
LISTED_ONLY = (
    "Only the queries Search Console lists are counted (its top queries by clicks each day, "
    "without anonymized queries), so these totals are lower than the property's clicks and "
    "impressions."
)
NO_TERMS = "The brand has no search terms, so branded and non-branded totals are unavailable."


def normalize(text: str) -> str:
    """Case-folded, with single spaces: how terms are stored and queries compared."""
    return " ".join(text.casefold().split())


def brand_pattern(terms: Sequence[str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    # Longest first, so a term inside a longer one never decides alone; whole words only.
    alternatives = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<!{_WORD})(?:{alternatives})(?!{_WORD})")


# A letter of a word: \w misses combining marks, so a Hindi vowel sign (the ी of जयपुरी)
# would end a word there. Indic scripts' blocks count whole (bar the danda, ।), as do
# Latin combining accents and the zero-width joiners.
_WORD = "[\\w\u0300-\u036f\u0900-\u0963\u0966-\u0dff\u200c\u200d]"


def is_branded(query: str, pattern: re.Pattern[str]) -> bool:
    return pattern.search(normalize(query)) is not None


# --- terms ------------------------------------------------------------------------------------


async def active_terms(session: AsyncSession, brand_id: UUID) -> list[SearchTerm]:
    return list(
        await session.scalars(
            select(SearchTerm)
            .where(SearchTerm.brand_id == brand_id, SearchTerm.archived_at.is_(None))
            .order_by(SearchTerm.term)
        )
    )


async def add_term(session: AsyncSession, ctx: OrgContext, brand_id: UUID, text: str) -> SearchTerm:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "only a person can set search terms")
    term = normalize(text)
    if not 2 <= len(term) <= 100:
        raise ProblemError(422, "invalid_term", "a search term has 2 to 100 characters")
    current = await active_terms(session, brand_id)
    if any(t.term == term for t in current):
        raise ProblemError(409, "term_exists", "the brand already has this search term")
    if len(current) >= MAX_TERMS:
        raise ProblemError(409, "too_many_terms", f"a brand has at most {MAX_TERMS} search terms")
    row = SearchTerm(
        organization_id=ctx.org_id, brand_id=brand_id, term=term, created_by=ctx.user_id
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.search_term.added",
        "search_term",
        row.id,
        {"brand_id": str(brand_id), "term": term},
    )
    return row


async def archive_term(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, term_id: UUID
) -> SearchTerm:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "only a person can set search terms")
    row = await session.get(SearchTerm, term_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("search term")
    if row.archived_at is not None:
        raise ProblemError(409, "term_archived", "this search term is already removed")
    row.archived_at = datetime.now(UTC)
    row.archived_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.search_term.archived",
        "search_term",
        row.id,
        {"brand_id": str(brand_id), "term": row.term},
    )
    return row


# --- reports ----------------------------------------------------------------------------------


@dataclass
class _Sums:
    queries: int = 0
    clicks: Decimal = Decimal(0)
    impressions: Decimal = Decimal(0)
    weighted: Decimal = Decimal(0)

    def add(self, clicks: Decimal, impressions: Decimal, weighted: Decimal) -> None:
        self.queries += 1
        self.clicks += clicks
        self.impressions += impressions
        self.weighted += weighted

    def out(self) -> dict[str, Any]:
        return {
            "queries": self.queries,
            "clicks": int(self.clicks),
            "impressions": int(self.impressions),
            **_ratios(self.clicks, self.impressions, self.weighted),
        }


def _ratios(clicks: Decimal, impressions: Decimal, weighted: Decimal) -> dict[str, str | None]:
    """Ratio of sums, as the KPIs search_query_ctr and search_query_position compute them; no
    impressions means no rate (unavailable), never 0."""
    if not impressions:
        return {"ctr": None, "position": None}
    ctr = (clicks / impressions * 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    position = (weighted / impressions).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return {"ctr": str(ctr), "position": str(position)}


def content_hash(report: SearchQueryReport) -> str:
    """SHA-256 of what the report states, in a stable form."""
    content = {
        "period": [report.period_start.isoformat(), report.period_end.isoformat()],
        "data_source_id": report.data_source_id and str(report.data_source_id),
        "realm": report.data_realm,
        "terms": report.terms,
        "rows": report.rows,
        "totals": report.totals,
        "days_with_data": report.days_with_data,
        "source_ids": report.source_ids,
        "provisional": report.provisional,
        "notes": report.notes,
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


async def create_report(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    period_start: date,
    period_end: date,
    realm: str = "live",
    data_source_id: UUID | None = None,
    today: date | None = None,
) -> SearchQueryReport:
    """Per-query totals over the period, stored so research can cite exactly these numbers."""
    if period_end < period_start:
        raise ProblemError(422, "validation_failed", "period_end is before period_start")
    if (period_end - period_start).days + 1 > MAX_PERIOD_DAYS:
        raise ProblemError(
            422, "period_too_long", f"a report covers at most {MAX_PERIOD_DAYS} days"
        )
    newer = aliased(MetricObservation)
    conditions = [
        MetricObservation.brand_id == brand_id,
        MetricObservation.entity_type == QUERY_ENTITY,
        MetricObservation.metric_key.in_(METRICS),
        MetricObservation.data_realm == realm,
        MetricObservation.value_status == "present",
        MetricObservation.period_start >= period_start,
        MetricObservation.period_end <= period_end,
        # An upper bound on the partition key: only the window's months are read.
        MetricObservation.period_start <= period_end,
        ~exists().where(newer.supersedes_id == MetricObservation.id),
    ]
    if data_source_id is not None:
        conditions.append(MetricObservation.data_source_id == data_source_id)

    # Two sources reporting the same query and day (a domain property and a URL-prefix
    # property of the same site) would count it twice: one source must be chosen.
    twice = await session.scalar(
        select(MetricObservation.entity_id)
        .where(*conditions)
        .group_by(
            MetricObservation.metric_key,
            MetricObservation.entity_id,
            MetricObservation.period_start,
            MetricObservation.period_end,
        )
        .having(func.count() > 1)
        .limit(1)
    )
    if twice is not None:
        raise ProblemError(
            409,
            "ambiguous_sources",
            "several sources report the same queries: choose one source",
        )

    def summed(metric: str) -> Any:
        return func.coalesce(
            func.sum(MetricObservation.value).filter(MetricObservation.metric_key == metric), 0
        )

    per_query = (
        await session.execute(
            select(
                MetricObservation.entity_id,
                summed(CLICKS),
                summed(IMPRESSIONS),
                summed(WEIGHTED),
                func.count(distinct(MetricObservation.period_start)),
            )
            .where(*conditions)
            .group_by(MetricObservation.entity_id)
        )
    ).all()
    if not per_query:
        raise ProblemError(
            409,
            "no_query_data",
            "there are no Search Console query rows for this brand in the period",
        )
    coverage = (
        await session.execute(
            select(
                DataSource.id,
                DataSource.settlement_days,
                func.max(MetricObservation.period_end),
                func.count(distinct(MetricObservation.period_start)),
            )
            .join(DataSource, DataSource.id == MetricObservation.data_source_id)
            .where(*conditions)
            .group_by(DataSource.id, DataSource.settlement_days)
        )
    ).all()
    days_with_data = await session.scalar(
        select(func.count(distinct(MetricObservation.period_start))).where(*conditions)
    )
    final_on = max(last + timedelta(days=days) for _, days, last, _ in coverage)
    # Without a day from the caller: the UTC day, never the host's own zone (t4 suspected).
    provisional = final_on >= (today or datetime.now(UTC).date())

    terms = [t.term for t in await active_terms(session, brand_id)]
    pattern = brand_pattern(terms)
    everything, branded, non_branded = _Sums(), _Sums(), _Sums()
    rows: list[dict[str, Any]] = []
    for query, clicks, impressions, weighted, days in per_query:
        everything.add(clicks, impressions, weighted)
        mark: bool | None = None
        if pattern is not None:
            mark = is_branded(query, pattern)
            (branded if mark else non_branded).add(clicks, impressions, weighted)
        rows.append(
            {
                "query": query,
                "clicks": int(clicks),
                "impressions": int(impressions),
                **_ratios(clicks, impressions, weighted),
                "days": int(days),
                "branded": mark,
            }
        )
    rows.sort(key=lambda r: (-r["clicks"], -r["impressions"], r["query"]))
    notes = [LISTED_ONLY]
    if pattern is None:
        notes.append(NO_TERMS)
    if provisional:
        notes.append(f"Provisional: the source may revise these numbers until {final_on}.")
    report = SearchQueryReport(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        period_start=period_start,
        period_end=period_end,
        data_source_id=data_source_id,
        data_realm=realm,
        terms=terms,
        rows=rows[:TOP_QUERIES],
        totals={
            "all": everything.out(),
            "branded": branded.out() if pattern is not None else None,
            "non_branded": non_branded.out() if pattern is not None else None,
        },
        days_with_data=int(days_with_data or 0),
        source_ids=sorted(str(source_id) for source_id, *_ in coverage),
        provisional=provisional,
        notes=notes,
        content_hash="0" * 64,
        computed_by_type=ctx.actor_type,
        computed_by_id=ctx.actor_id,
    )
    report.content_hash = content_hash(report)
    session.add(report)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "measurement.search_query_report.created",
        "search_query_report",
        report.id,
        {
            "brand_id": str(brand_id),
            "period": [period_start.isoformat(), period_end.isoformat()],
            "realm": realm,
            "queries": everything.queries,
            "sha256": report.content_hash,
        },
    )
    return report


async def get_report(session: AsyncSession, brand_id: UUID, report_id: UUID) -> SearchQueryReport:
    report = await session.get(SearchQueryReport, report_id)
    if report is None or report.brand_id != brand_id:
        raise not_found("search query report")
    return report


async def reports(
    session: AsyncSession, brand_id: UUID, limit: int = 50
) -> list[SearchQueryReport]:
    return list(
        await session.scalars(
            select(SearchQueryReport)
            .where(SearchQueryReport.brand_id == brand_id)
            .order_by(SearchQueryReport.computed_at.desc(), SearchQueryReport.id.desc())
            .limit(limit)
        )
    )
