"""Opportunities made from trend signals (backlog 6.9.1): kind ``trend``.

A person makes one from a new signal. Code then records the signal as a research source,
a finding citing it (its summary is the signal's numbers in words, graded as the source
allows) and the opportunity linked to that finding, scored like any other. One opportunity
per signal (a unique index), and none while the same search term already has a trend
opportunity that was not rejected.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.opportunities import service
from mos.opportunities.models import ContentOpportunity
from mos.research import trends
from mos.research.models import ResearchFinding, ResearchSource, TrendSignal
from mos.research.service import Citation, create_finding


@dataclass(frozen=True)
class Made:
    opportunity: ContentOpportunity
    finding: ResearchFinding
    source: ResearchSource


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
        select(TrendSignal)
        .where(TrendSignal.id == signal_id, TrendSignal.brand_id == brand_id)
        .with_for_update()
    )
    if signal is None:
        raise not_found("trend")
    if signal.status != "new":
        raise ProblemError(409, f"trend_{signal.status}", f"this trend is already {signal.status}")
    existing = await session.scalar(
        select(ContentOpportunity.id)
        .join(TrendSignal, TrendSignal.id == ContentOpportunity.trend_signal_id)
        .where(
            ContentOpportunity.brand_id == brand_id,
            ContentOpportunity.status != "rejected",
            TrendSignal.term == signal.term,
        )
        .limit(1)
    )
    if existing is not None:
        raise ProblemError(
            409,
            "opportunity_exists",
            "this search term already has a trend opportunity",
            {"opportunity_id": str(existing)},
        )
    source = await trends.add_source(session, ctx, signal)
    evidence = trends.sentence(signal)
    finding, _ = await create_finding(
        session,
        ctx,
        brand_id,
        topic=signal.term,
        summary=evidence,
        relevance=relevance,
        evidence_grade=source.max_grade,
        citations=[Citation(source.id)],
    )
    opportunity = await service.create(
        session,
        ctx,
        brand_id,
        topic=signal.term,
        description=evidence,
        risks=[],
        links=service.Links(objective_ids, segment_ids, [finding.id]),
        audience_fit=audience_fit,
        effort=effort,
        risk_level=risk_level,
        now=now,
        trend_signal_id=signal.id,
    )
    await trends.use(session, ctx, signal, opportunity.id)
    return Made(opportunity, finding, source)
