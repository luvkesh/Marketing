"""Opportunities made from queries the site's pages compete for (kind ``overlap``) or that no
page fits (kind ``gap``) (backlog 6.10.3).

A person makes one from a new signal. Code then records the signal as a research source, a
finding citing it (its summary names the query and the pages with their numbers, graded as
the source allows) and the opportunity linked to that finding, scored like any other. One
opportunity per signal (a unique index), and none while the same query already has an
opportunity of the same kind that was not rejected.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.opportunities import service
from mos.opportunities.models import ContentOpportunity
from mos.research import query_pages
from mos.research.models import QueryPageSignal, ResearchFinding, ResearchSource
from mos.research.service import Citation, create_finding

MAX_TOPIC: Final = 200


@dataclass(frozen=True)
class Made:
    opportunity: ContentOpportunity
    finding: ResearchFinding
    source: ResearchSource


def topic_of(signal: QueryPageSignal) -> str:
    if signal.kind == "overlap":
        return f"Pages competing for “{signal.query}”"[:MAX_TOPIC]
    return f"A page for “{signal.query}”"[:MAX_TOPIC]


async def make(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    signal_id: UUID,
    *,
    relevance: Decimal,
    objective_ids: list[UUID],
    segment_ids: list[UUID],
    audience_fit: int | None,
    effort: int | None,
    risk_level: int | None,
    now: datetime,
) -> Made:
    signal = await session.scalar(
        select(QueryPageSignal)
        .where(QueryPageSignal.id == signal_id, QueryPageSignal.brand_id == brand_id)
        .with_for_update()
    )
    if signal is None:
        raise not_found("search query")
    query_pages.refuse_unless_new(signal)
    existing = await session.scalar(
        select(ContentOpportunity.id)
        .join(QueryPageSignal, QueryPageSignal.id == ContentOpportunity.query_page_signal_id)
        .where(
            ContentOpportunity.brand_id == brand_id,
            ContentOpportunity.status != "rejected",
            QueryPageSignal.kind == signal.kind,
            QueryPageSignal.query == signal.query,
        )
        .limit(1)
    )
    if existing is not None:
        raise ProblemError(
            409,
            "opportunity_exists",
            f"this search query already has an opportunity of kind {signal.kind}",
            {"opportunity_id": str(existing)},
        )
    source = await query_pages.add_source(session, ctx, signal)
    evidence = query_pages.sentence(signal)
    topic = topic_of(signal)
    finding, _ = await create_finding(
        session,
        ctx,
        brand_id,
        topic=topic,
        summary=evidence,
        relevance=relevance,
        evidence_grade=source.max_grade,
        citations=[Citation(source.id)],
    )
    opportunity = await service.create(
        session,
        ctx,
        brand_id,
        topic=topic,
        description=evidence,
        risks=[],
        links=service.Links(objective_ids, segment_ids, [finding.id]),
        audience_fit=audience_fit,
        effort=effort,
        risk_level=risk_level,
        now=now,
        query_page=(signal.kind, signal.id),
    )
    await query_pages.use(session, ctx, signal, opportunity.id)
    return Made(opportunity, finding, source)
