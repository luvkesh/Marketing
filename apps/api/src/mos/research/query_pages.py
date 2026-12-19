"""Queries the site's pages compete for, and queries no page fits (backlog 6.10.3).

Detection computes them in code (``mos.measurement.query_overlaps``) from the Search Console
rows per query and page that measurement stores, and keeps each once per source, query and
window with the query's totals and each listed page's numbers. It runs after each Search
Console query and page sync and when a person asks. One can be dismissed with a reason, or
cited as research and made into an ``overlap`` or ``gap`` opportunity
(``mos.opportunities.query_pages``). Nothing here calls a model.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement import query_overlaps
from mos.measurement.models import DataSource
from mos.measurement.query_overlaps import Comparison, Overlap
from mos.measurement.search_queries import active_terms
from mos.research.models import QueryPageSignal, ResearchSource
from mos.research.service import record_source

DETECTED = "research.query_pages_detected"
MAX_LIST = 200
# Pages named in a sentence; the rest are counted.
MAX_NAMED = 5


@dataclass(frozen=True)
class Detection:
    comparisons: list[Comparison]
    created: list[QueryPageSignal]
    # Signals of these windows that were already kept.
    unchanged: int


def _value(values: list[dict[str, Any]], kpi: str) -> str:
    found = next((v for v in values if v["kpi"] == kpi), None)
    if found is None or found["status"] != "ok":
        return "unavailable"
    return str(found["value"])


def percent(share: Decimal) -> str:
    return str((share * 100).quantize(Decimal(1)))


def sentence(signal: QueryPageSignal) -> str:
    """The query and pages the signal names, with their numbers, from what is stored."""
    window = f"{signal.window_start} to {signal.window_end}"
    pages = []
    for page in signal.pages[:MAX_NAMED]:
        pages.append(
            f"{page['url']} ({_value(page['values'], 'query_page_impressions')} impressions, "
            f"{percent(Decimal(page['share']))}% of them, "
            f"average position {_value(page['values'], 'query_page_position')})"
        )
    more = len(signal.pages) - MAX_NAMED
    listed = "; ".join(pages) + (f"; and {more} more" if more > 0 else "")
    head = (
        f"Search Console listed “{signal.query}” with at least {signal.impressions} "
        f"impressions and {signal.clicks} clicks from {window}"
    )
    if signal.kind == "overlap":
        competing = sum(1 for p in signal.pages if p["competes"])
        return f"{head}. {competing} of the site's pages compete for it: {listed}."
    return (
        f"{head}, but no page of the site is in the first 20 results for it on average: {listed}."
    )


def _page(page: query_overlaps.PageShare) -> dict[str, Any]:
    return {
        "url": page.url,
        "days": page.days,
        "share": str(page.share),
        "competes": page.competes,
        "values": [v.model_dump(mode="json") for v in page.values],
    }


def content_hash(signal: QueryPageSignal) -> str:
    content = {
        "source": signal.source,
        "data_source_id": str(signal.data_source_id),
        "kind": signal.kind,
        "query": signal.query,
        "window": [signal.window_start.isoformat(), signal.window_end.isoformat()],
        "totals": signal.totals,
        "pages": signal.pages,
        "provisional": signal.provisional,
        "methodology": signal.methodology,
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _signal(
    ctx: OrgContext, brand_id: UUID, comparison: Comparison, overlap: Overlap, now: datetime
) -> QueryPageSignal:
    return QueryPageSignal(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        source="search_console",
        data_source_id=comparison.data_source_id,
        kind=overlap.kind,
        query=overlap.query,
        window_start=comparison.window.start,
        window_end=comparison.window.end,
        impressions=overlap.impressions,
        clicks=overlap.clicks,
        best_position=overlap.best_position,
        totals=[v.model_dump(mode="json") for v in overlap.totals],
        pages=[_page(p) for p in overlap.pages],
        provisional=comparison.provisional,
        methodology=comparison.methodology,
        status="new",
        data_realm=comparison.realm,
        computed_at=now,
    )


async def detect(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    today: date,
    realm: str = "live",
    data_source_id: UUID | None = None,
) -> Detection:
    """Each source's queries with competing pages or no fitting page, newest 28 days."""
    found = await query_overlaps.sources(
        session, brand_id, realm=realm, data_source_id=data_source_id
    )
    if not found:
        raise ProblemError(
            409, "no_query_page_data", "there are no Search Console query and page rows"
        )
    terms = [t.term for t in await active_terms(session, brand_id)]
    comparisons: list[Comparison] = []
    created: list[QueryPageSignal] = []
    unchanged = 0
    now = datetime.now(UTC)
    for source in found:
        comparison = await query_overlaps.compare(session, source, today=today, terms=terms)
        comparisons.append(comparison)
        kept = set(
            await session.scalars(
                select(QueryPageSignal.query).where(
                    QueryPageSignal.brand_id == brand_id,
                    QueryPageSignal.data_source_id == source.id,
                    QueryPageSignal.window_end == comparison.window.end,
                )
            )
        )
        for overlap in comparison.overlaps:
            if overlap.query in kept:
                unchanged += 1
                continue
            signal = _signal(ctx, brand_id, comparison, overlap, now)
            session.add(signal)
            created.append(signal)
    if created:
        await session.flush()
        await audit.record(
            session,
            ctx,
            DETECTED,
            "brand",
            brand_id,
            {
                "realm": realm,
                "methodology": query_overlaps.METHODOLOGY,
                "sources": [
                    {
                        "data_source_id": str(c.data_source_id),
                        "window": [c.window.start.isoformat(), c.window.end.isoformat()],
                        "considered": c.considered,
                    }
                    for c in comparisons
                ],
                "overlaps": sum(1 for s in created if s.kind == "overlap"),
                "gaps": sum(1 for s in created if s.kind == "gap"),
                "unchanged": unchanged,
            },
        )
    return Detection(comparisons, created, unchanged)


async def detect_after_sync(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, data_source_id: UUID
) -> Detection | None:
    """After a Search Console query and page sync: the source's signals, or None while it
    has too few days or no rows. In a savepoint, so the sync is kept either way."""
    source = await session.get(DataSource, data_source_id)
    if source is None or source.brand_id != brand_id:
        return None
    try:
        async with session.begin_nested():
            return await detect(
                session,
                ctx,
                brand_id,
                today=datetime.now(UTC).date(),
                realm=source.data_realm,
                data_source_id=data_source_id,
            )
    except ProblemError as problem:
        if problem.code in ("not_enough_days", "no_query_page_data"):
            return None
        raise


async def signals(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[QueryPageSignal]:
    query = select(QueryPageSignal).where(QueryPageSignal.brand_id == brand_id)
    if kind is not None:
        query = query.where(QueryPageSignal.kind == kind)
    if status is not None:
        query = query.where(QueryPageSignal.status == status)
    order = (
        QueryPageSignal.window_end.desc(),
        QueryPageSignal.impressions.desc(),
        QueryPageSignal.query,
        QueryPageSignal.id,
    )
    return list(await session.scalars(query.order_by(*order).limit(min(limit, MAX_LIST))))


async def get(session: AsyncSession, brand_id: UUID, signal_id: UUID) -> QueryPageSignal:
    signal = await session.get(QueryPageSignal, signal_id)
    if signal is None or signal.brand_id != brand_id:
        raise not_found("search query")
    return signal


def refuse_unless_new(signal: QueryPageSignal) -> None:
    if signal.status != "new":
        raise ProblemError(
            409, f"query_{signal.status}", f"this search query is already {signal.status}"
        )


def _set_status(signal: QueryPageSignal, ctx: OrgContext, status: str, reason: str | None) -> None:
    signal.status = status
    signal.status_reason = reason
    signal.status_changed_by = ctx.user_id
    signal.status_changed_at = datetime.now(UTC)


async def dismiss(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, signal_id: UUID, reason: str
) -> QueryPageSignal:
    signal = await get(session, brand_id, signal_id)
    refuse_unless_new(signal)
    _set_status(signal, ctx, "dismissed", reason)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.query_page_dismissed",
        "query_page_signal",
        signal.id,
        {"brand_id": str(brand_id), "kind": signal.kind, "reason": reason},
    )
    return signal


async def use(
    session: AsyncSession, ctx: OrgContext, signal: QueryPageSignal, opportunity_id: UUID
) -> None:
    """The signal became an opportunity (called by ``mos.opportunities.query_pages``)."""
    _set_status(signal, ctx, "used", None)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.query_page_used",
        "query_page_signal",
        signal.id,
        {"brand_id": str(signal.brand_id), "opportunity_id": str(opportunity_id)},
    )


async def add_source(
    session: AsyncSession, ctx: OrgContext, signal: QueryPageSignal
) -> ResearchSource:
    """The signal as a research source a finding can cite: computed from measured counts
    (A), at most B while the source may still revise them."""
    what = "Pages competing for" if signal.kind == "overlap" else "No fitting page for"
    return await record_source(
        session,
        ctx,
        ResearchSource(
            organization_id=ctx.org_id,
            brand_id=signal.brand_id,
            kind="query_page_signal",
            max_grade="B" if signal.provisional else "A",
            title=(f"{what} “{signal.query}”, {signal.window_start} to {signal.window_end}")[:300],
            publisher="Measurement (Search Console)",
            retrieved_at=signal.computed_at,
            content_hash=content_hash(signal),
            excerpt=sentence(signal),
            query_page_signal_id=signal.id,
            data_realm=signal.data_realm,
            created_by_type="user" if ctx.actor_type == "user" else "agent",
            created_by_id=ctx.actor_id,
        ),
    )
