"""Guideline proposals from the brand's own website (backlog 3.2.1, part 3; PRD BI-03).

A person with ``guidelines.write`` asks for proposals from a finished read of the site
(``mos.research.site``). The outbox event starts the ``ProfileDraft`` workflow, which runs
``d2.brand_profiler`` on the read's captured pages and the brand's confirmed sections, and
records its answer here. Each proposal becomes an AI-proposed guideline section version
(``brand.service.propose_section``) in the agent run's name, citing the pages it rests on;
people confirm or reject each one on the Guidelines page, as any proposal. Nothing is
confirmed by the agent or by this module. Every write is audited.
"""

from datetime import datetime
from typing import Any, Final, get_args
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    BrandProfileProposals,
    BrandProfileRequest,
    ProfileSection,
    SitePage,
)
from mos.audit import service as audit
from mos.brand import service as brand_service
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.outbox import service as outbox
from mos.research.models import (
    OPEN_PROFILE_DRAFT,
    ResearchCapture,
    ResearchProfileDraft,
    ResearchSiteRead,
    ResearchSource,
)
from mos.tenancy.models import Brand

PROFILER: Final = "d2.brand_profiler"
REQUESTED: Final = "research.profile_draft_requested"
SECTIONS: Final[tuple[str, ...]] = get_args(ProfileSection)
MAX_PAGES: Final = 50
# How a flag the agent's checks raised reads to a person deciding on the proposal.
_WARNINGS: Final = {
    "replaces_confirmed": "Accepting it replaces the confirmed section.",
    "unsupported_number": "It has a number that its quotes do not contain: {detail}.",
}


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(403, "person_required", "a person asks for guideline proposals")
    return who


async def _pages(session: AsyncSession, site_read_id: UUID) -> list[ResearchSource]:
    """The read's captured pages, in reading order."""
    rows = await session.scalars(
        select(ResearchSource)
        .join(ResearchCapture, ResearchCapture.source_id == ResearchSource.id)
        .where(ResearchCapture.site_read_id == site_read_id, ResearchCapture.status == "captured")
        .order_by(ResearchCapture.created_at, ResearchCapture.id)
        .limit(MAX_PAGES)
    )
    return list(rows)


async def ask(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, site_read_id: UUID
) -> ResearchProfileDraft:
    """Records a person's request for proposals from a finished site read."""
    who = _person(ctx)
    read = await session.get(ResearchSiteRead, site_read_id)
    if read is None or read.brand_id != brand_id:
        raise not_found("site read")
    if read.status != "read":
        raise ProblemError(409, "site_read_not_finished", "wait until the site has been read")
    pages = await _pages(session, site_read_id)
    if not pages:
        raise ProblemError(422, "no_pages", "no page of the site could be read")
    row = ResearchProfileDraft(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        site_read_id=site_read_id,
        status="requested",
        requested_by=who,
        gaps=[],
        proposals=[],
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409,
            "profile_draft_in_progress",
            "the brand profiler is already drafting proposals for this brand",
        ) from None
    data = {"brand_id": str(brand_id), "site_read_id": str(site_read_id), "pages": len(pages)}
    await audit.record(
        session, ctx, "research.profile_draft_requested", "research_profile_draft", row.id, data
    )
    await outbox.emit(
        session, ctx, REQUESTED, "research_profile_draft", row.id, data, brand_id=brand_id
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, draft_id: UUID) -> ResearchProfileDraft:
    row = await session.get(ResearchProfileDraft, draft_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("profile draft")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, *, limit: int = 20
) -> list[ResearchProfileDraft]:
    """Newest first."""
    rows = await session.scalars(
        select(ResearchProfileDraft)
        .where(ResearchProfileDraft.brand_id == brand_id)
        .order_by(ResearchProfileDraft.created_at.desc(), ResearchProfileDraft.id.desc())
        .limit(limit)
    )
    return list(rows)


async def profiler_input(session: AsyncSession, row: ResearchProfileDraft) -> BrandProfileRequest:
    """The read's pages (described, not their text) and which sections are confirmed."""
    brand = await session.get(Brand, row.brand_id)
    read = await session.get(ResearchSiteRead, row.site_read_id)
    if brand is None or read is None:
        raise not_found("brand")
    pages = await _pages(session, row.site_read_id)
    if not pages:
        raise ProblemError(422, "no_pages", "no page of the site could be read")
    confirmed, _ = await brand_service.guidelines_overview(session, row.brand_id)
    return BrandProfileRequest.model_validate(
        {
            "brand_name": brand.name,
            "domain": read.domain,
            "pages": [
                SitePage(
                    source_id=p.id,
                    title=p.title[:300],
                    url=(p.url or "")[:2000],
                    retrieved_at=p.retrieved_at,
                )
                for p in pages
            ],
            "sections": list(SECTIONS),
            "confirmed_sections": [g.section for g in confirmed if g.section in SECTIONS],
        }
    )


async def _locked(session: AsyncSession, draft_id: UUID) -> ResearchProfileDraft:
    row = await session.get(ResearchProfileDraft, draft_id, with_for_update=True)
    if row is None:
        raise not_found("profile draft")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, draft_id: UUID, instance_id: UUID
) -> ResearchProfileDraft:
    row = await _locked(session, draft_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the proposals are already being drafted")
    row.status = "drafting"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.profile_draft_started",
        "research_profile_draft",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


def _warnings(issues: list[dict[str, Any]], index: int) -> list[str]:
    prefix = f"proposals[{index}]."
    found = []
    for issue in issues:
        template = _WARNINGS.get(str(issue.get("code")))
        if template is not None and str(issue.get("path", "")).startswith(prefix):
            found.append(template.format(detail=issue.get("detail", "")))
    return found


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    draft_id: UUID,
    execution_id: UUID,
    output: BrandProfileProposals,
    issues: list[dict[str, Any]],
    now: datetime,
) -> ResearchProfileDraft:
    """Keeps the agent's answer and files each proposal as an AI-proposed guideline section
    in the agent run's name. ``issues`` are the run's validation issues; its flags become
    warnings on the proposals they concern (blocking ones never reach here)."""
    row = await _locked(session, draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        raise ProblemError(409, "profile_draft_closed", "the request is already answered")
    cited = {c.source_id for p in output.proposals for c in p.citations}
    sources = {
        s.id: s
        for s in await session.scalars(
            select(ResearchSource).where(
                ResearchSource.id.in_(cited), ResearchSource.brand_id == row.brand_id
            )
        )
    }
    agent = OrgContext(org_id=row.organization_id, actor_type="agent", actor_id=execution_id)
    kept: list[dict[str, Any]] = []
    for index, proposal in enumerate(output.proposals):
        citations = [
            {
                "source_id": str(c.source_id),
                "quote": c.quote,
                "title": source.title if (source := sources.get(c.source_id)) else None,
                "url": source.url if source else None,
            }
            for c in proposal.citations
        ]
        guideline = await brand_service.propose_section(
            session,
            agent,
            row.brand_id,
            proposal.section,
            {"text": proposal.text},
            rationale=proposal.rationale,
            source_refs=list(
                dict.fromkeys(f"research_source:{c.source_id}" for c in proposal.citations)
            ),
        )
        kept.append(
            {
                "section": proposal.section,
                "text": proposal.text,
                "rationale": proposal.rationale,
                "citations": citations,
                "warnings": _warnings(issues, index),
                "guideline_id": str(guideline.id),
            }
        )
    row.status = "proposed"
    row.agent_execution_id = execution_id
    row.summary = output.summary
    row.gaps = list(output.gaps)
    row.confidence = output.confidence
    row.proposals = kept
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.profile_draft_proposed",
        "research_profile_draft",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "sections": [p["section"] for p in kept],
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, draft_id: UUID, reason: str, now: datetime
) -> ResearchProfileDraft:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.profile_draft_failed",
        "research_profile_draft",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row
