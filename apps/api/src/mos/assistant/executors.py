"""What a confirmed request runs (``mos.assistant.actions``).

Each executor calls one public function of the module that owns the work, with the
OrgContext of the person who confirmed it, as the app's own route for it does: the person is
the one who asked (``requested_by``), and the module's own checks and audit events apply.
None has an outside side effect: each records a request that a workflow answers later (an
agent run whose result waits for people), or reads the brand's own stored numbers (looking
for rising searches). A module's refusal (a ``ProblemError``) is the request's failure, in
its words.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.assistant.actions import (
    KeywordQuestionArgs,
    MonthlyPlanArgs,
    ResearchQuestionArgs,
    SeoArgs,
    SuggestionArgs,
)
from mos.core.db import OrgContext
from mos.opportunities import suggestions
from mos.planning import monthly
from mos.research import questions, trends
from mos.research import service as research
from mos.website import seo, sites


@dataclass(frozen=True)
class Done:
    """What the request made, the page that shows it, and a sentence for the person."""

    kind: str
    id: UUID | None
    path: str
    sentence: str


Executor = Callable[[AsyncSession, OrgContext, UUID, Any, date], Awaitable[Done]]


async def _research(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: ResearchQuestionArgs, today: date
) -> Done:
    row = await questions.ask(session, ctx, brand_id, question=args.question)
    return Done(
        "research_question",
        row.id,
        f"research/questions/{row.id}",
        "The research agent has your question. Its answer will be on Research questions, "
        "with findings for you to accept or reject.",
    )


async def _keywords(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: KeywordQuestionArgs, today: date
) -> Done:
    row = await questions.ask(
        session,
        ctx,
        brand_id,
        question=args.question,
        source_ids=[args.source_id],
        agent=questions.KEYWORDS,
    )
    return Done(
        "research_question",
        row.id,
        f"research/questions/{row.id}",
        "The keyword analyst has your question. Its topics will be on Research questions, "
        "for you to accept or reject.",
    )


async def _trends(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: Any, today: date
) -> Done:
    found = await trends.detect(
        session, ctx, brand_id, today=today, realm=await research.org_realm(session, ctx)
    )
    count = len(found.created)
    words = (
        "No new rising searches"
        if count == 0
        else f"{count} new rising search{'' if count == 1 else 'es'}"
    )
    return Done(
        "trend_detection",
        found.comparison.data_source_id,
        "opportunities",
        f"{words} in the last two weeks of your Search Console numbers.",
    )


async def _plan(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: MonthlyPlanArgs, today: date
) -> Done:
    row = await monthly.request_plan(
        session, ctx, brand_id, month=args.month, entries_wanted=args.entries_wanted
    )
    return Done(
        "monthly_plan",
        row.id,
        f"calendar/plans/{row.id}",
        f"The planner is drafting {row.month:%B %Y}. The plan will wait for your approval on "
        "Monthly plans.",
    )


async def _suggest(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: SuggestionArgs, today: date
) -> Done:
    row = await suggestions.ask(session, ctx, brand_id, focus=args.focus)
    return Done(
        "opportunity_suggestion",
        row.id,
        f"opportunities/suggestions/{row.id}",
        "The opportunity analyst is looking at your research findings. Its ideas will wait "
        "for you on Opportunity ideas.",
    )


async def _seo(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, args: SeoArgs, today: date
) -> Done:
    site = await sites.get(session, brand_id, args.site_id)
    row = await seo.ask(session, ctx, site, page_refs=None, today=today)
    return Done(
        "seo_suggestion",
        row.id,
        f"website/{site.id}/seo/{row.id}",
        "The SEO strategist is reading what we know about the site's pages. Its titles and "
        "descriptions will wait for you on the site's search suggestions.",
    )


EXECUTORS: Final[dict[str, Executor]] = {
    "research.ask": _research,
    "research.keywords": _keywords,
    "research.detect_trends": _trends,
    "planning.monthly_plan": _plan,
    "opportunities.suggest": _suggest,
    "website.seo_suggest": _seo,
}
