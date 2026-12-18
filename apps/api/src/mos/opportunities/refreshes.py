"""Opportunities made from pages that lost search clicks or position (backlog 6.10.2): kind
``refresh``.

A person makes one from a new page refresh proposal. Code then records the proposal as a
research source, a finding citing it (its summary is the before and after numbers in words,
graded as the source allows) and the opportunity linked to that finding, scored like any
other. One opportunity per proposal (a unique index), and none while the same page already
has a refresh opportunity that was not rejected.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.opportunities import service
from mos.opportunities.models import ContentOpportunity
from mos.research import refreshes
from mos.research.models import PageRefreshSignal, ResearchFinding, ResearchSource
from mos.research.service import Citation, create_finding

MAX_TOPIC: Final = 200


@dataclass(frozen=True)
class Made:
    opportunity: ContentOpportunity
    finding: ResearchFinding
    source: ResearchSource


def topic_of(url: str) -> str:
    """ "Refresh /flights/goa" (the page's path, or its address when it has none)."""
    parts = urlsplit(url)
    return f"Refresh {parts.path or url}"[:MAX_TOPIC]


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
        select(PageRefreshSignal)
        .where(PageRefreshSignal.id == signal_id, PageRefreshSignal.brand_id == brand_id)
        .with_for_update()
    )
    if signal is None:
        raise not_found("page refresh")
    refreshes.refuse_unless_new(signal)
    existing = await session.scalar(
        select(ContentOpportunity.id)
        .join(PageRefreshSignal, PageRefreshSignal.id == ContentOpportunity.page_refresh_signal_id)
        .where(
            ContentOpportunity.brand_id == brand_id,
            ContentOpportunity.status != "rejected",
            PageRefreshSignal.url == signal.url,
        )
        .limit(1)
    )
    if existing is not None:
        raise ProblemError(
            409,
            "opportunity_exists",
            "this page already has a refresh opportunity",
            {"opportunity_id": str(existing)},
        )
    source = await refreshes.add_source(session, ctx, signal)
    evidence = refreshes.sentence(signal)
    topic = topic_of(signal.url)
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
        page_refresh_signal_id=signal.id,
    )
    await refreshes.use(session, ctx, signal, opportunity.id)
    return Made(opportunity, finding, source)
