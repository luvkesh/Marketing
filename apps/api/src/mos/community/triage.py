"""The community manager's suggestions (backlog 5.6.1 part 2, 5.6.2 part 2).

A person asks for suggestions on the inbox. The new comments nobody has categorized yet (at
most 50, newest first) are chosen then: comments the escalation rule sent to a person are
never given to the agent. The outbox event starts the ``CommunityTriage`` workflow, which
runs ``d9.community_manager`` and applies its answer here, to each comment that is still new
and uncategorized (a person or a rule may have got there first):

- the category is recorded as the agent's (``categorized_by = 'agent'``), with its note and
  confidence; a person can change it;
- ``escalate`` escalates the comment, so a person answers it;
- a suggested reply is kept on the comment for a person to edit and send. It is dropped when
  it names an always-human topic (``escalation_terms@1``), is too long for the platform, or
  the category takes no reply.

Nothing is sent: replies are written and sent by people (``community.replies``). Every write
is audited.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import CommunityTriage as TriageAnswer
from mos.agents.contracts import TriageComment, TriagedComment, TriageRequest
from mos.audit import service as audit
from mos.community import messages
from mos.community.escalation import escalation
from mos.community.models import (
    MAX_TRIAGE_COMMENTS,
    OPEN_TRIAGE,
    CommunityComment,
    CommunityTriage,
)
from mos.community.replies import reply_length, reply_limit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.outbox import service as outbox
from mos.publishing.models import Publication
from mos.tenancy.models import Brand

AGENT: Final = "d9.community_manager"
REQUESTED: Final = "community.triage_requested"
# Requests a brand may have waiting or being analysed at once (each one costs a run).
MAX_OPEN: Final = 1
REPLIED: Final = ("question", "praise", "complaint")
KIND: Final = "comments"
MAX_POST_TEXT: Final = 5_000


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(
            403, "person_required", "a person asks for suggestions and decides on them"
        )
    return ctx.user_id


def _untouched() -> Any:
    """Comments nobody has looked at: new, and categorized by no rule, agent or person."""
    return (CommunityComment.status == "new") & CommunityComment.category.is_(None)


async def ask(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> CommunityTriage:
    """Records a person's request with the brand's newest untouched comments."""
    who = _person(ctx)
    waiting = await session.scalar(
        select(func.count())
        .select_from(CommunityTriage)
        .where(
            CommunityTriage.brand_id == brand_id,
            CommunityTriage.kind == KIND,
            CommunityTriage.status.in_(OPEN_TRIAGE),
        )
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ProblemError(
            409, "too_many_requests", "the community manager is already reading the comments"
        )
    comments = list(
        await session.scalars(
            select(CommunityComment)
            .where(CommunityComment.brand_id == brand_id, _untouched())
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
            .limit(MAX_TRIAGE_COMMENTS)
        )
    )
    if not comments:
        raise ProblemError(422, "nothing_to_sort", "no new comments are waiting to be sorted")
    return await record_request(session, ctx, brand_id, comments, who)


async def record_request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    comments: list[CommunityComment],
    who: UUID,
    *,
    auto: bool = False,
) -> CommunityTriage:
    """Keeps a request for the community manager over ``comments`` and starts its workflow.
    ``auto``: First Hello asked (``mos.community.first_hello``), ``who`` is the person who
    turned it on."""
    return await record_items(
        session,
        ctx,
        brand_id,
        kind=KIND,
        ids=[c.id for c in comments],
        realms={c.data_realm for c in comments},
        who=who,
        auto=auto,
    )


async def record_items(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    kind: str,
    ids: list[UUID],
    realms: set[str],
    who: UUID,
    auto: bool,
) -> CommunityTriage:
    """Keeps a request for the community manager over the comments or (``kind`` reviews,
    ``mos.reputation.first_hello``) the reviews ``ids`` and starts its workflow."""
    row = CommunityTriage(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        status="requested",
        requested_by=who,
        auto=auto,
        kind=kind,
        comment_ids=ids,
        results=[],
        # Demo items are badged wherever they are shown, mixed or not.
        data_realm=realms.pop() if len(realms) == 1 else "demo",
    )
    session.add(row)
    await session.flush()
    data = {"brand_id": str(brand_id), "comments": len(ids), "auto": auto, "kind": kind}
    await audit.record(session, ctx, "community_triage.requested", "community_triage", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "community_triage", row.id, data, brand_id=brand_id)
    return row


async def get(session: AsyncSession, brand_id: UUID, triage_id: UUID) -> CommunityTriage:
    row = await session.get(CommunityTriage, triage_id)
    if row is None or row.brand_id != brand_id or row.kind != KIND:
        raise not_found("triage")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, *, limit: int = 20
) -> list[CommunityTriage]:
    """Newest first."""
    rows = await session.scalars(
        select(CommunityTriage)
        .where(CommunityTriage.brand_id == brand_id, CommunityTriage.kind == KIND)
        .order_by(CommunityTriage.created_at.desc(), CommunityTriage.id.desc())
        .limit(limit)
    )
    return list(rows)


def post_text(publication: Publication | None) -> str | None:
    """The copy we published, as one text (the post the comment is on)."""
    if publication is None:
        return None
    copy = publication.content.get("copy")
    if not isinstance(copy, dict):
        return None
    parts: list[str] = []
    for value in copy.values():
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(v for v in value if isinstance(v, str))
    text = "\n\n".join(p.strip() for p in parts if p.strip())
    return text[:MAX_POST_TEXT] or None


async def agent_input(
    session: AsyncSession, row: CommunityTriage, booking_links: Mapping[UUID, str] | None = None
) -> TriageRequest:
    """The comments still untouched, with the post each one is on and, from
    ``booking_links``, the booking page its author may be offered."""
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    comments = list(
        await session.scalars(
            select(CommunityComment)
            .where(CommunityComment.id.in_(row.comment_ids), _untouched())
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
        )
    )
    if not comments:
        raise ProblemError(
            422, "nothing_to_sort", "People sorted these comments before the agent could."
        )
    publication_ids = {c.publication_id for c in comments if c.publication_id is not None}
    publications = {
        p.id: p
        for p in await session.scalars(
            select(Publication).where(Publication.id.in_(publication_ids))
        )
    }
    earlier = {c.id: await messages.earlier(session, c) for c in comments}
    return TriageRequest(
        brand_name=brand.name,
        language=brand.default_language,
        comments=[
            TriageComment(
                ref=str(c.id),
                channel=c.channel,
                text=c.text,
                earlier="\n".join(e.text for e in earlier[c.id] if e.text)[-5_000:] or None,
                post_text=post_text(publications.get(c.publication_id))
                if c.publication_id is not None
                else None,
                reply_limit=reply_limit(c.channel),
                booking_link=(booking_links or {}).get(c.id),
            )
            for c in comments
        ],
    )


async def _locked(session: AsyncSession, triage_id: UUID) -> CommunityTriage:
    row = await session.get(CommunityTriage, triage_id, with_for_update=True)
    if row is None:
        raise not_found("triage")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, triage_id: UUID, instance_id: UUID
) -> CommunityTriage:
    row = await _locked(session, triage_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the request is already being analysed")
    row.status = "analysing"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community_triage.analysing",
        "community_triage",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


def _reply_problem(comment: CommunityComment, category: str, reply: str | None) -> str | None:
    """Why a suggested reply is not kept, or None to keep it."""
    if reply is None or not reply.strip():
        return None
    if category not in REPLIED:
        return f"No reply is suggested for {category}."
    match = escalation(reply)
    if match is not None:
        return f"The suggested reply was dropped: {match.because()}."
    limit = reply_limit(comment.channel)
    if reply_length(comment.channel, reply.strip()) > limit:
        return f"The suggested reply was dropped: longer than {limit} characters."
    return None


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    triage_id: UUID,
    execution_id: UUID,
    agent_ref: str,
    output: TriageAnswer,
    now: datetime,
    booking_links: Mapping[UUID, str] | None = None,
) -> CommunityTriage:
    """Applies the agent's answer to each comment it covers that is still untouched.
    ``booking_links``: see ``first_hello.after_triage``."""
    row = await _locked(session, triage_id)
    if row.status not in OPEN_TRIAGE:
        raise ProblemError(409, "triage_closed", "the request is already answered or failed")
    given = set(row.comment_ids)
    answers: dict[UUID, TriagedComment] = {}
    for item in output.comments:
        try:
            comment_id = UUID(item.ref)
        except ValueError:
            continue
        if comment_id in given:
            answers.setdefault(comment_id, item)
    comments = {
        c.id: c
        for c in await session.scalars(
            select(CommunityComment).where(CommunityComment.id.in_(list(answers))).with_for_update()
        )
    }
    results: list[dict[str, Any]] = []
    changed: list[str] = []
    applied: list[tuple[CommunityComment, str, str]] = []
    for comment_id, item in answers.items():
        comment = comments.get(comment_id)
        result: dict[str, Any] = {
            "comment_id": str(comment_id),
            "category": item.category,
            "confidence": item.confidence,
            "applied": False,
            "reply": False,
            "note": None,
        }
        results.append(result)
        if comment is None or comment.status != "new" or comment.category is not None:
            result["note"] = "Someone sorted this comment first."
            continue
        comment.category = item.category
        comment.categorized_by = "agent"
        comment.triage_id = row.id
        comment.suggestion_note = item.rationale.strip()[:500]
        comment.suggestion_confidence = item.confidence
        if item.category == "escalate":
            comment.status = "escalated"
            comment.escalated_because = f"{agent_ref}: {item.rationale.strip()}"[:300]
        problem = _reply_problem(comment, item.category, item.reply)
        if problem is None and item.reply is not None and item.reply.strip():
            comment.suggested_reply = item.reply.strip()
            result["reply"] = True
        result["note"] = problem
        result["applied"] = True
        changed.append(str(comment.id))
        applied.append((comment, item.category, item.confidence))
    await finish(session, ctx, row, execution_id, agent_ref, results, changed, now)
    if row.auto:
        from mos.community import first_hello  # here: it imports this module

        holdings = {
            comment.id: item.holding
            for comment, _, _ in applied
            if (item := answers[comment.id]).holding and comment.channel in messages.CHANNELS
        }
        await first_hello.after_triage(
            session, ctx, row, agent_ref, applied, booking_links, holdings
        )
        await first_hello.consider(session, ctx, row.brand_id)
    return row


async def finish(
    session: AsyncSession,
    ctx: OrgContext,
    row: CommunityTriage,
    execution_id: UUID,
    agent_ref: str,
    results: list[dict[str, Any]],
    applied: list[str],
    now: datetime,
) -> None:
    """Keeps the agent's answer on the request (``results``: one item per comment or review
    it answered) and audits it."""
    row.status = "answered"
    row.agent_execution_id = execution_id
    row.results = results
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community_triage.answered",
        "community_triage",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "kind": row.kind,
            "agent_execution_id": str(execution_id),
            "agent": agent_ref,
            "answered": len(results),
            "applied": applied,
            "escalated": sum(1 for r in results if r["applied"] and r["category"] == "escalate"),
            "replies": sum(1 for r in results if r["reply"]),
        },
    )


async def locked(session: AsyncSession, triage_id: UUID) -> CommunityTriage:
    """The request, locked for its answer."""
    return await _locked(session, triage_id)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, triage_id: UUID, reason: str, now: datetime
) -> CommunityTriage:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, triage_id)
    if row.status not in OPEN_TRIAGE:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community_triage.failed",
        "community_triage",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row
