"""``build``: the context items for one agent run, read only from the memory scopes the
agent's definition declares, each labelled with its trust (AGENT_ARCHITECTURE.md §5).

Sources so far:

- confirmed_knowledge: current confirmed business facts (CONFIRMED).
- proposed_knowledge: proposed facts and AI-proposed guideline sections (AI OBSERVATION).
- brand_guidelines: current confirmed guideline sections (CONFIRMED).
- approved_claims: approved claims valid today, the brand's own date (CONFIRMED), cited
  by claim id.
- audience_insights: confirmed segments (CONFIRMED) and AI-proposed ones (AI OBSERVATION).
- experiment_results: promoted learning records (CONFIRMED: a person accepted each one),
  each with its classification in plain words (backlog 8.5.1). An observational learning
  says it was seen together, not proven to cause.

strategy_history and performance_history have no source here (KPI values reach agents as
calculations in their input or through read-only tools, never as free text). Every read
runs under row-level security and is limited to one brand.
"""

import json
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any, Final
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.context import ContextItem
from mos.agents.definition import AgentDefinition
from mos.audience.models import AudienceSegment
from mos.brand import service as brand_service
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.core.timezones import local_today
from mos.creative import brand_card
from mos.knowledge import facts
from mos.learnings import service as learnings
from mos.tenancy.models import Brand

MAX_ITEM_CHARS: Final = 4_000
MAX_ITEMS_PER_SCOPE: Final = 50
TRUNCATED: Final = " …[truncated]"

Source = Callable[[AsyncSession, UUID, date], Awaitable[list[ContextItem]]]


async def build(
    session: AsyncSession,
    ctx: OrgContext,
    definition: AgentDefinition,
    brand_id: UUID,
    *,
    today: date | None = None,
) -> list[ContextItem]:
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    day = today or await brand_today(session, brand_id)
    items: list[ContextItem] = []
    for scope in definition.memory_scopes:
        source = SOURCES.get(scope)
        if source is not None:
            items += (await source(session, brand_id, day))[:MAX_ITEMS_PER_SCOPE]
    return items


async def brand_today(session: AsyncSession, brand_id: UUID) -> date:
    """The brand's own date now (its time zone), the "today" agents read by: claims valid
    today, this month and last month."""
    brand = await session.get(Brand, brand_id)
    return local_today(None if brand is None else brand.timezone)


def _text(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) > MAX_ITEM_CHARS:
        return text[: MAX_ITEM_CHARS - len(TRUNCATED)] + TRUNCATED
    return text


async def confirmed_facts(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    confirmed, _ = await facts.overview(session, brand_id)
    return [
        ContextItem(
            "confirmed_knowledge", "confirmed", f.key, _text(f.value), f"fact:{f.key}@v{f.version}"
        )
        for f in confirmed
    ]


async def proposals(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    _, proposed = await facts.overview(session, brand_id)
    items = [
        ContextItem(
            "proposed_knowledge", "unverified", f.key, _text(f.value), f"fact:{f.key}@v{f.version}"
        )
        for f in proposed
    ]
    _, sections = await brand_service.guidelines_overview(session, brand_id)
    items += [
        ContextItem(
            "proposed_knowledge",
            "unverified",
            f"guideline: {s.section}",
            _text(s.content),
            f"guideline:{s.section}@v{s.version}",
        )
        for s in sections
    ]
    return items


async def guidelines(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    """The brand card first (position, personality, main and niche customers, picture look,
    how to treat inspirations, occasions and platforms), then every confirmed section."""
    confirmed, _ = await brand_service.guidelines_overview(session, brand_id)
    card = await brand_card.load(session, brand_id)
    first = (
        []
        if card.text is None
        else [ContextItem("brand_guidelines", "confirmed", "brand_style", card.text, card.ref)]
    )
    return first + [
        ContextItem(
            "brand_guidelines",
            "confirmed",
            s.section,
            _text(s.content),
            f"guideline:{s.section}@v{s.version}",
        )
        for s in confirmed
    ]


async def approved_claims(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    rows = await session.scalars(
        select(ApprovedClaim)
        .where(
            ApprovedClaim.brand_id == brand_id,
            ApprovedClaim.status == "approved",
            or_(ApprovedClaim.valid_from.is_(None), ApprovedClaim.valid_from <= day),
            or_(ApprovedClaim.valid_to.is_(None), ApprovedClaim.valid_to >= day),
        )
        .order_by(ApprovedClaim.created_at, ApprovedClaim.id)
    )
    items = []
    for claim in rows:
        markets = f" (markets: {', '.join(claim.markets)})" if claim.markets else ""
        items.append(
            ContextItem(
                "approved_claims",
                "confirmed",
                f"approved claim{markets}",
                _text(claim.claim_text),
                f"claim:{claim.id}",
            )
        )
    return items


async def audiences(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    rows = await session.scalars(
        select(AudienceSegment)
        .where(
            AudienceSegment.brand_id == brand_id,
            AudienceSegment.status.in_(("confirmed", "ai_proposed")),
        )
        .order_by(AudienceSegment.name)
    )
    items = []
    for segment in rows:
        body = {
            "description": segment.description,
            "journey_stage": segment.journey_stage,
            "definition": segment.definition,
        }
        items.append(
            ContextItem(
                "audience_insights",
                "confirmed" if segment.status == "confirmed" else "unverified",
                segment.name,
                _text({k: v for k, v in body.items() if v}),
                f"audience:{segment.id}",
            )
        )
    return items


async def promoted_learnings(session: AsyncSession, brand_id: UUID, day: date) -> list[ContextItem]:
    items = []
    for row in await learnings.promoted(session, brand_id):
        value = learnings.fact_value(row)
        body = {k: value[k] for k in ("statement", "classification", "meaning", "kpi_key")}
        body["scope"] = {k: v for k, v in value["scope"].items() if v}
        items.append(
            ContextItem(
                "experiment_results",
                "confirmed",
                f"{row.classification} learning: {row.kpi_key}",
                _text(body),
                f"learning:{row.id}",
            )
        )
    return items


SOURCES: Final[dict[str, Source]] = {
    "confirmed_knowledge": confirmed_facts,
    "proposed_knowledge": proposals,
    "brand_guidelines": guidelines,
    "approved_claims": approved_claims,
    "audience_insights": audiences,
    "experiment_results": promoted_learnings,
}
