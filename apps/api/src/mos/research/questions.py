"""Questions for the research agent (backlog 3.1.5, part 2).

A person asks a question about the market, competitors or the audience, with the sources
the agent may read (or the brand's 30 most recent). The outbox event starts the
``ResearchQuestion`` workflow, which runs ``d2.market_researcher`` and records its answer
here: a summary, the gaps the sources could not fill, and findings kept as proposals. The
agent's citations were already checked (only listed sources it read, graded within them);
nothing becomes a finding until a person accepts it, and the finding is then recorded in
that person's name with the agent run that proposed it. Every write is audited.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import ResearchFindings, ResearchRequest, ResearchSourceRef
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.outbox import service as outbox
from mos.research import service as svc
from mos.research.models import (
    OPEN_QUESTION,
    ResearchFinding,
    ResearchQuestion,
    ResearchSource,
)
from mos.tenancy.models import Brand

RESEARCHER: Final = "d2.market_researcher"
ASKED: Final = "research.question_asked"
MAX_SOURCES: Final = 30
# Questions a brand may have waiting or being researched at once (each one costs a run).
MAX_OPEN: Final = 3


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(
            403, "person_required", "a person asks questions and decides on findings"
        )
    return who


async def ask(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    question: str,
    source_ids: list[UUID] | None = None,
) -> ResearchQuestion:
    """Records a person's question with the sources the agent may read: the ones given, or
    the brand's ``MAX_SOURCES`` most recent."""
    who = _person(ctx)
    text = " ".join(question.split())
    if not 3 <= len(text) <= 500:
        raise ProblemError(422, "validation_failed", "a question has 3 to 500 characters")
    if source_ids is None:
        chosen = list(
            await session.scalars(
                select(ResearchSource.id)
                .where(ResearchSource.brand_id == brand_id)
                .order_by(ResearchSource.created_at.desc(), ResearchSource.id.desc())
                .limit(MAX_SOURCES)
            )
        )
    else:
        chosen = list(dict.fromkeys(source_ids))
        if len(chosen) > MAX_SOURCES:
            raise ProblemError(422, "too_many_sources", f"at most {MAX_SOURCES} sources")
        found = set(
            await session.scalars(
                select(ResearchSource.id).where(
                    ResearchSource.id.in_(chosen), ResearchSource.brand_id == brand_id
                )
            )
        )
        missing = [str(i) for i in chosen if i not in found]
        if missing:
            raise ProblemError(422, "source_not_found", "unknown source for this brand", missing)
    if not chosen:
        raise ProblemError(
            422, "no_sources", "record or capture a source before asking the research agent"
        )
    waiting = await session.scalar(
        select(func.count())
        .select_from(ResearchQuestion)
        .where(ResearchQuestion.brand_id == brand_id, ResearchQuestion.status.in_(OPEN_QUESTION))
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ProblemError(
            409, "too_many_questions", f"at most {MAX_OPEN} questions are researched at once"
        )
    row = ResearchQuestion(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        question=text,
        status="requested",
        requested_by=who,
        source_ids=chosen,
        gaps=[],
        proposals=[],
        data_realm=await svc.org_realm(session, ctx),
    )
    session.add(row)
    await session.flush()
    data = {"brand_id": str(brand_id), "sources": len(chosen)}
    await audit.record(session, ctx, "research_question.asked", "research_question", row.id, data)
    await outbox.emit(session, ctx, ASKED, "research_question", row.id, data, brand_id=brand_id)
    return row


async def get(session: AsyncSession, brand_id: UUID, question_id: UUID) -> ResearchQuestion:
    row = await session.get(ResearchQuestion, question_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("question")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, *, limit: int = 50
) -> list[ResearchQuestion]:
    """Newest first."""
    rows = await session.scalars(
        select(ResearchQuestion)
        .where(ResearchQuestion.brand_id == brand_id)
        .order_by(ResearchQuestion.created_at.desc(), ResearchQuestion.id.desc())
        .limit(limit)
    )
    return list(rows)


async def researcher_input(session: AsyncSession, row: ResearchQuestion) -> ResearchRequest:
    """The question and its sources, described without their content: the agent reads them
    through its tools, so its citations show what it read."""
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    sources = {
        s.id: s
        for s in await session.scalars(
            select(ResearchSource).where(ResearchSource.id.in_(row.source_ids))
        )
    }
    refs = [
        ResearchSourceRef(
            source_id=s.id,
            kind=s.kind,
            title=s.title,
            publisher=s.publisher,
            retrieved_at=s.retrieved_at,
            max_grade=s.max_grade,
        )
        for i in row.source_ids
        if (s := sources.get(i)) is not None
    ]
    return ResearchRequest(question=row.question, brand_name=brand.name, sources=refs)


async def _locked(session: AsyncSession, question_id: UUID) -> ResearchQuestion:
    row = await session.get(ResearchQuestion, question_id, with_for_update=True)
    if row is None:
        raise not_found("question")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, question_id: UUID, instance_id: UUID
) -> ResearchQuestion:
    row = await _locked(session, question_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the question is already being researched")
    row.status = "researching"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research_question.researching",
        "research_question",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    question_id: UUID,
    execution_id: UUID,
    output: ResearchFindings,
    now: datetime,
) -> ResearchQuestion:
    """Keeps the agent's answer; each finding waits for a person. A citation of a source
    the question did not list (the agent's checks refuse that already) is kept as an issue,
    and such a proposal cannot be accepted."""
    row = await _locked(session, question_id)
    if row.status not in OPEN_QUESTION:
        raise ProblemError(409, "question_closed", "the question is already answered or failed")
    listed_ids = {str(i) for i in row.source_ids}
    proposals = []
    for finding in output.findings:
        proposal: dict[str, Any] = finding.model_dump(mode="json")
        unknown = [c.source_id for c in finding.citations if str(c.source_id) not in listed_ids]
        proposal["issues"] = [f"cites a source the question did not list: {u}" for u in unknown]
        proposal["status"] = "pending"
        proposals.append(proposal)
    row.status = "answered"
    row.agent_execution_id = execution_id
    row.summary = output.summary
    row.gaps = list(output.gaps)
    row.confidence = output.confidence
    row.proposals = proposals
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research_question.answered",
        "research_question",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "proposals": len(proposals),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, question_id: UUID, reason: str, now: datetime
) -> ResearchQuestion:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, question_id)
    if row.status not in OPEN_QUESTION:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research_question.failed",
        "research_question",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row


async def _pending(
    session: AsyncSession, brand_id: UUID, question_id: UUID, index: int
) -> tuple[ResearchQuestion, dict[str, Any]]:
    row = await session.get(ResearchQuestion, question_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("question")
    if not 0 <= index < len(row.proposals):
        raise not_found("proposal")
    proposal = row.proposals[index]
    if proposal["status"] != "pending":
        raise ProblemError(
            409, "already_decided", f"this proposal was already {proposal['status']}"
        )
    return row, proposal


def _decided(
    row: ResearchQuestion, index: int, who: UUID, now: datetime, **fields: Any
) -> dict[str, Any]:
    proposal = dict(row.proposals[index]) | fields
    proposal |= {"decided_by": str(who), "decided_at": now.isoformat()}
    # A new list, so the JSONB column is written.
    row.proposals = [proposal if i == index else p for i, p in enumerate(row.proposals)]
    return proposal


async def accept(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    question_id: UUID,
    index: int,
    now: datetime,
) -> tuple[ResearchQuestion, ResearchFinding]:
    """Records the proposal as a finding in the person's name, naming the agent run that
    proposed it. The finding's rules apply again (sources of the brand, grade within them)."""
    who = _person(ctx)
    row, proposal = await _pending(session, brand_id, question_id, index)
    if proposal.get("issues"):
        raise ProblemError(
            422, "proposal_has_issues", "this proposal cannot be accepted", proposal["issues"]
        )
    finding, _ = await svc.create_finding(
        session,
        ctx,
        brand_id,
        topic=proposal["topic"],
        summary=proposal["summary"],
        relevance=(Decimal(proposal["relevance"]) / 100).quantize(Decimal("0.01")),
        evidence_grade=proposal["evidence_grade"],
        citations=[
            svc.Citation(UUID(c["source_id"]), c.get("locator"), c.get("quote"))
            for c in proposal["citations"]
        ],
        proposed_by_execution_id=row.agent_execution_id,
    )
    _decided(row, index, who, now, status="accepted", finding_id=str(finding.id))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research_question.proposal_accepted",
        "research_question",
        row.id,
        {"brand_id": str(brand_id), "proposal": index, "finding_id": str(finding.id)},
    )
    return row, finding


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    question_id: UUID,
    index: int,
    note: str | None,
    now: datetime,
) -> ResearchQuestion:
    who = _person(ctx)
    row, _ = await _pending(session, brand_id, question_id, index)
    kept = note.strip()[:500] if note and note.strip() else None
    _decided(row, index, who, now, status="rejected", note=kept)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research_question.proposal_rejected",
        "research_question",
        row.id,
        {"brand_id": str(brand_id), "proposal": index, "note": kept is not None},
    )
    return row
