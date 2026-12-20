"""Opportunities suggested by the opportunity analyst (backlog 3.3.3, part 2).

A person asks for suggestions, optionally with a focus. The brand's most relevant active
findings (at most 50) are chosen then. The outbox event starts the ``OpportunitySuggestion``
workflow, which runs ``d3.opportunity_analyst`` and records its answer here: a summary, the
gaps, and candidate opportunities. The agent's links were already checked (findings it was
given or read, objectives and segments it was given). Nothing becomes an opportunity until a
person accepts a candidate: it is then recorded in that person's name with the agent run that
proposed it, its links checked again, and scored by code (``opportunities.service``). Every
write is audited.
"""

from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    FindingRef,
    ObjectiveRef,
    OpportunityCandidates,
    OpportunityRequest,
    SegmentRef,
)
from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.objectives.models import BusinessObjective
from mos.opportunities import service as svc
from mos.opportunities.models import (
    MAX_SUGGESTION_FINDINGS,
    OPEN_SUGGESTION,
    ContentOpportunity,
    OpportunitySuggestion,
)
from mos.outbox import service as outbox
from mos.research.models import ResearchFinding
from mos.research.service import active_findings, org_realm
from mos.tenancy.models import Brand

ANALYST: Final = "d3.opportunity_analyst"
REQUESTED: Final = "opportunities.suggestions_requested"
# Requests a brand may have waiting or being analysed at once (each one costs a run).
MAX_OPEN: Final = 2
# Opportunity topics the agent should not repeat: everything not rejected.
TAKEN_STATUSES: Final = ("new", "accepted", "planned")
MAX_TOPICS: Final = 100


def _person(ctx: OrgContext) -> UUID:
    who = ctx.user_id or ctx.actor_id
    if ctx.actor_type != "user" or who is None:
        raise ProblemError(
            403, "person_required", "a person asks for suggestions and decides on them"
        )
    return who


async def ask(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    focus: str | None = None,
    emit: bool = True,
) -> OpportunitySuggestion:
    """Records a person's request with the brand's most relevant active findings.
    ``emit=False``: the caller runs the workflow itself (a month kit, backlog 3.4.4)."""
    who = _person(ctx)
    text = " ".join(focus.split()) if focus else ""
    if len(text) > 500:
        raise ProblemError(422, "validation_failed", "a focus has at most 500 characters")
    findings = await active_findings(session, brand_id, limit=MAX_SUGGESTION_FINDINGS)
    if not findings:
        raise ProblemError(
            422, "no_findings", "record a research finding before asking for opportunities"
        )
    waiting = await session.scalar(
        select(func.count())
        .select_from(OpportunitySuggestion)
        .where(
            OpportunitySuggestion.brand_id == brand_id,
            OpportunitySuggestion.status.in_(OPEN_SUGGESTION),
        )
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ProblemError(
            409, "too_many_requests", f"at most {MAX_OPEN} requests are analysed at once"
        )
    row = OpportunitySuggestion(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        focus=text or None,
        status="requested",
        requested_by=who,
        finding_ids=[f.id for f in findings],
        gaps=[],
        candidates=[],
        data_realm=svc.realm_of(await org_realm(session, ctx), findings),
    )
    session.add(row)
    await session.flush()
    data = {"brand_id": str(brand_id), "findings": len(findings), "focus": row.focus is not None}
    await audit.record(
        session, ctx, "opportunity_suggestion.requested", "opportunity_suggestion", row.id, data
    )
    if emit:
        await outbox.emit(
            session, ctx, REQUESTED, "opportunity_suggestion", row.id, data, brand_id=brand_id
        )
    return row


async def get(session: AsyncSession, brand_id: UUID, suggestion_id: UUID) -> OpportunitySuggestion:
    row = await session.get(OpportunitySuggestion, suggestion_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("suggestion")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, *, limit: int = 50
) -> list[OpportunitySuggestion]:
    """Newest first."""
    rows = await session.scalars(
        select(OpportunitySuggestion)
        .where(OpportunitySuggestion.brand_id == brand_id)
        .order_by(OpportunitySuggestion.created_at.desc(), OpportunitySuggestion.id.desc())
        .limit(limit)
    )
    return list(rows)


async def analyst_input(session: AsyncSession, row: OpportunitySuggestion) -> OpportunityRequest:
    """The findings chosen when the person asked that are still active, the brand's active
    objectives and audience segments, and the topics of its opportunities."""
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    found = {
        f.id: f
        for f in await session.scalars(
            select(ResearchFinding).where(
                ResearchFinding.id.in_(row.finding_ids), ResearchFinding.status == "active"
            )
        )
    }
    findings = [
        FindingRef(
            finding_id=f.id,
            topic=f.topic,
            summary=f.summary[:1_000],
            evidence_grade=f.evidence_grade,
            relevance=round(f.relevance * 100),
        )
        for i in row.finding_ids
        if (f := found.get(i)) is not None
    ]
    if not findings:
        raise ProblemError(422, "no_findings", "the findings were archived before the analysis")
    objectives = await session.scalars(
        select(BusinessObjective)
        .where(BusinessObjective.brand_id == row.brand_id, BusinessObjective.status == "active")
        .order_by(BusinessObjective.created_at, BusinessObjective.id)
        .limit(20)
    )
    segments = await session.scalars(
        select(AudienceSegment)
        .where(AudienceSegment.brand_id == row.brand_id, AudienceSegment.status != "archived")
        .order_by(AudienceSegment.created_at, AudienceSegment.id)
        .limit(20)
    )
    topics = await session.scalars(
        select(ContentOpportunity.topic)
        .where(
            ContentOpportunity.brand_id == row.brand_id,
            ContentOpportunity.status.in_(TAKEN_STATUSES),
        )
        .order_by(ContentOpportunity.created_at.desc(), ContentOpportunity.id.desc())
        .limit(MAX_TOPICS)
    )
    return OpportunityRequest(
        brand_name=brand.name,
        focus=row.focus,
        findings=findings,
        objectives=[ObjectiveRef(objective_id=o.id, name=o.name) for o in objectives],
        segments=[SegmentRef(segment_id=s.id, name=s.name) for s in segments],
        existing_topics=list(topics),
    )


async def _locked(session: AsyncSession, suggestion_id: UUID) -> OpportunitySuggestion:
    row = await session.get(OpportunitySuggestion, suggestion_id, with_for_update=True)
    if row is None:
        raise not_found("suggestion")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, suggestion_id: UUID, instance_id: UUID
) -> OpportunitySuggestion:
    row = await _locked(session, suggestion_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the request is already being analysed")
    row.status = "analysing"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_suggestion.analysing",
        "opportunity_suggestion",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


def _topic_key(topic: str) -> str:
    return " ".join(topic.casefold().split())


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    suggestion_id: UUID,
    execution_id: UUID,
    output: OpportunityCandidates,
    now: datetime,
) -> OpportunitySuggestion:
    """Keeps the agent's answer; each candidate waits for a person. A candidate linking a
    finding that is not an active finding of the brand (the agent's checks refuse unknown
    ones already) is kept with an issue and cannot be accepted; one repeating an open topic
    carries a warning."""
    row = await _locked(session, suggestion_id)
    if row.status not in OPEN_SUGGESTION:
        raise ProblemError(409, "suggestion_closed", "the request is already answered or failed")
    linked = {f for c in output.candidates for f in c.finding_ids}
    active = set(
        await session.scalars(
            select(ResearchFinding.id).where(
                ResearchFinding.id.in_(linked),
                ResearchFinding.brand_id == row.brand_id,
                ResearchFinding.status == "active",
            )
        )
        if linked
        else []
    )
    taken = {
        _topic_key(t)
        for t in await session.scalars(
            select(ContentOpportunity.topic).where(
                ContentOpportunity.brand_id == row.brand_id,
                ContentOpportunity.status.in_(TAKEN_STATUSES),
            )
        )
    }
    candidates = []
    for candidate in output.candidates:
        item: dict[str, Any] = candidate.model_dump(mode="json")
        stray = [str(f) for f in candidate.finding_ids if f not in active]
        item["issues"] = [f"links a finding that is not active for the brand: {f}" for f in stray]
        item["warnings"] = (
            ["The brand already has an opportunity with this topic."]
            if _topic_key(candidate.topic) in taken
            else []
        )
        item["status"] = "pending"
        candidates.append(item)
    row.status = "answered"
    row.agent_execution_id = execution_id
    row.summary = output.summary
    row.gaps = list(output.gaps)
    row.confidence = output.confidence
    row.candidates = candidates
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_suggestion.answered",
        "opportunity_suggestion",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "candidates": len(candidates),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, suggestion_id: UUID, reason: str, now: datetime
) -> OpportunitySuggestion:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, suggestion_id)
    if row.status not in OPEN_SUGGESTION:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_suggestion.failed",
        "opportunity_suggestion",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row


async def _pending(
    session: AsyncSession, brand_id: UUID, suggestion_id: UUID, index: int
) -> tuple[OpportunitySuggestion, dict[str, Any]]:
    row = await session.get(OpportunitySuggestion, suggestion_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("suggestion")
    if not 0 <= index < len(row.candidates):
        raise not_found("candidate")
    candidate = row.candidates[index]
    if candidate["status"] != "pending":
        raise ProblemError(
            409, "already_decided", f"this candidate was already {candidate['status']}"
        )
    return row, candidate


def _decided(
    row: OpportunitySuggestion, index: int, who: UUID, now: datetime, **fields: Any
) -> dict[str, Any]:
    candidate = dict(row.candidates[index]) | fields
    candidate |= {"decided_by": str(who), "decided_at": now.isoformat()}
    # A new list, so the JSONB column is written.
    row.candidates = [candidate if i == index else c for i, c in enumerate(row.candidates)]
    return candidate


async def accept(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    suggestion_id: UUID,
    index: int,
    now: datetime,
) -> tuple[OpportunitySuggestion, ContentOpportunity]:
    """Records the candidate as an opportunity in the person's name, naming the agent run
    that proposed it. The opportunity's rules apply again (links of the brand, findings
    active, at least one finding), and code scores it."""
    who = _person(ctx)
    row, candidate = await _pending(session, brand_id, suggestion_id, index)
    if candidate.get("issues"):
        raise ProblemError(
            422,
            "candidate_has_issues",
            "this candidate cannot be accepted",
            candidate["issues"],
        )
    opportunity = await svc.create(
        session,
        ctx,
        brand_id,
        topic=candidate["topic"],
        description=candidate["description"],
        risks=list(candidate["risks"]),
        links=svc.Links(
            objective_ids=[UUID(i) for i in candidate["objective_ids"]],
            segment_ids=[UUID(i) for i in candidate["segment_ids"]],
            finding_ids=[UUID(i) for i in candidate["finding_ids"]],
        ),
        audience_fit=None,
        effort=None,
        risk_level=None,
        now=now,
        proposed_by_execution_id=row.agent_execution_id,
    )
    _decided(row, index, who, now, status="accepted", opportunity_id=str(opportunity.id))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_suggestion.candidate_accepted",
        "opportunity_suggestion",
        row.id,
        {"brand_id": str(brand_id), "candidate": index, "opportunity_id": str(opportunity.id)},
    )
    return row, opportunity


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    suggestion_id: UUID,
    index: int,
    note: str | None,
    now: datetime,
) -> OpportunitySuggestion:
    who = _person(ctx)
    row, _ = await _pending(session, brand_id, suggestion_id, index)
    kept = note.strip()[:500] if note and note.strip() else None
    _decided(row, index, who, now, status="rejected", note=kept)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "opportunity_suggestion.candidate_rejected",
        "opportunity_suggestion",
        row.id,
        {"brand_id": str(brand_id), "candidate": index, "note": kept is not None},
    )
    return row
