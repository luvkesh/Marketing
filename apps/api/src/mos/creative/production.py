"""Content production (backlog 4.1.4): an approved brief becomes master content that has
passed its QA checks and the Brand Guardian's review, ready for a person to approve.

A person asks (``request``); the ``ContentProduction`` workflow starts from the outbox
event and works in cycles. In each, the copywriter writes a version (``record_copy`` keeps
it from the agent's stored run, in the run's name, and sends it to QA, which runs the
deterministic checks); a version that passed them goes to the Brand Guardian
(``record_review`` keeps its verdict as the AI review). A failed cycle returns the version
to its writer with the problems found (``revision`` gives the copywriter both), until the
third failed cycle, which escalates: the version stays in QA, with its reviews, for a
person. A version that passes both waits in QA for a person to approve it (``ready``); the
workflow never approves content.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import CopyRevision, MasterCopy
from mos.agents.models import AgentExecution
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import ahead, master, qa, qa_team
from mos.creative.models import (
    MAX_PRODUCTION_CYCLES,
    OPEN_PRODUCTION,
    ContentBrief,
    ContentProduction,
    MasterContent,
    QaReview,
)
from mos.outbox import service as outbox
from mos.plans import credits

WRITER: Final = "d4.copywriter"
COPY_CONTRACT: Final = "creative.master_copy@1"
REQUESTED: Final = "creative.production_requested"
MAX_PROBLEMS: Final = 20
_WRITE: Final = frozenset({"creative.write"})


def _credit_key(production_id: UUID) -> str:
    return f"production:{production_id}"


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks for content production")
    return ctx.actor_id


async def get(session: AsyncSession, brand_id: UUID, production_id: UUID) -> ContentProduction:
    row = await session.get(ContentProduction, production_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("content production")
    return row


async def _locked(session: AsyncSession, production_id: UUID) -> ContentProduction:
    row = await session.get(ContentProduction, production_id, with_for_update=True)
    if row is None:
        raise not_found("content production")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    brief_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[ContentProduction]:
    """Newest first."""
    query = select(ContentProduction).where(ContentProduction.brand_id == brand_id)
    if brief_id is not None:
        query = query.where(ContentProduction.brief_id == brief_id)
    if status is not None:
        query = query.where(ContentProduction.status == status)
    rows = await session.scalars(
        query.order_by(ContentProduction.created_at.desc(), ContentProduction.id.desc()).limit(
            limit
        )
    )
    return list(rows)


async def request(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, brief_id: UUID
) -> ContentProduction:
    """A person asks for master content for an approved brief. Refused while the brief has
    a production at work or a version someone is writing or checking."""
    who = _person(ctx)
    brief = await session.get(ContentBrief, brief_id, with_for_update=True)
    if brief is None or brief.brand_id != brand_id:
        raise not_found("brief")
    if not await ahead.brief_written_from(session, brief):
        raise ProblemError(409, "brief_not_approved", "content is produced for an approved brief")
    busy = await session.scalar(
        select(ContentProduction.id).where(
            ContentProduction.brief_id == brief_id,
            ContentProduction.status.in_(OPEN_PRODUCTION),
        )
    )
    if busy is not None:
        raise ProblemError(
            409,
            "production_in_progress",
            "content for this brief is being produced",
            {"production_id": str(busy)},
        )
    open_version = await session.scalar(
        select(MasterContent.id).where(
            MasterContent.brief_id == brief_id, MasterContent.status.in_(("draft", "in_qa"))
        )
    )
    if open_version is not None:
        raise ProblemError(
            409,
            "content_in_progress",
            "a version of this brief's content is being written or checked",
            {"master_content_id": str(open_version)},
        )
    row = ContentProduction(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        brief_id=brief_id,
        status="requested",
        requested_by=who,
        cycles=0,
        data_realm=brief.data_realm,
    )
    session.add(row)
    await session.flush()
    # A priced plan pays for the post when it is asked for (409 credits_exhausted when it
    # cannot); a production that fails gives it back.
    await credits.spend(session, ctx, "post", key=_credit_key(row.id), by="content production")
    data = {"brand_id": str(brand_id), "brief_id": str(brief_id)}
    await audit.record(
        session, ctx, "content_production.requested", "content_production", row.id, data
    )
    await outbox.emit(
        session, ctx, REQUESTED, "content_production", row.id, data, brand_id=brand_id
    )
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, instance_id: UUID
) -> ContentProduction:
    row = await _locked(session, production_id)
    if row.status != "requested":
        return row
    row.status, row.workflow_instance_id = "writing", instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "content_production.started",
        "content_production",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    return row


def problems_of(review: QaReview) -> list[str]:
    """What a failed review found, one line each, for the copywriter's next version."""
    lines: list[str] = []
    for check in review.checks:
        if check.get("outcome") != "failed":
            continue
        for f in check.get("findings", []):
            line = f"{f.get('field')}: {f.get('rule')}"
            if f.get("excerpt"):
                line += f' ("{f["excerpt"]}")'
            if f.get("suggestion"):
                line += f". Suggestion: {f['suggestion']}"
            lines.append(line[:500])
        if not check.get("findings"):
            lines.append(_without_findings(check)[:500])
    return lines[:MAX_PROBLEMS]


def _without_findings(check: dict[str, Any]) -> str:
    """Why a review that listed nothing to fix failed, in words a person can act on: a
    score under the bar for the AI team's work, or the reviewer's verdict."""
    score, verdict = check.get("score"), check.get("verdict")
    # A score of 0 with nothing that works and nothing to fix is no score at all (missing is
    # not zero); the version page says the same (apps/web/lib/qa-words.ts scoreGiven).
    if score == 0 and verdict == "pass" and not check.get("strengths"):
        return "The review gave no score and named nothing to fix: ask the QA team again"
    if isinstance(score, int) and verdict == "pass":
        return (
            f"The content review scored it {score} out of 100; your AI team's work needs "
            f"{qa_team.STRICT_SCORE} to pass. It named nothing to fix: make it clearer and stronger"
        )
    if verdict == "reject":
        return "The review turned it down without saying why: write it again from the brief"
    return "The review asked for changes without naming them: make it clearer and stronger"


async def _newest_failed(session: AsyncSession, master_id: UUID) -> QaReview | None:
    newest = await session.scalar(
        select(QaReview)
        .where(QaReview.master_content_id == master_id)
        .order_by(QaReview.created_at.desc(), QaReview.id.desc())
        .limit(1)
    )
    return newest if newest is not None and newest.outcome == "failed" else None


async def revision(session: AsyncSession, row: ContentProduction) -> CopyRevision | None:
    """The newest version and what its failed review found, or None on the first cycle."""
    if row.master_content_id is None:
        return None
    version = await session.get(MasterContent, row.master_content_id)
    failed = await _newest_failed(session, row.master_content_id)
    if version is None or failed is None:
        return None
    return CopyRevision(
        headline=version.headline[:200],
        core_message=version.core_message[:1_000],
        body=version.body[:20_000],
        problems=problems_of(failed) or ["The review failed; revise the version."],
    )


def _writer(run: AgentExecution) -> OrgContext:
    """The copywriter's run, acting on what it wrote (never a decision)."""
    return OrgContext(run.organization_id, "agent", run.id, permissions=_WRITE)


async def _close(
    session: AsyncSession, ctx: OrgContext, row: ContentProduction, status: str, reason: str | None
) -> ContentProduction:
    row.status, row.reason, row.finished_at = status, reason, datetime.now(UTC)
    await session.flush()
    if status == "failed":
        await credits.refund(
            session, ctx, key=_credit_key(row.id), by="content production",
            reason="the post could not be written",
        )  # fmt: skip
    await audit.record(
        session,
        ctx,
        f"content_production.{status}",
        "content_production",
        row.id,
        {"cycles": row.cycles, "reason": reason, "master_content_id": str(row.master_content_id)},
    )
    return row


async def _failed_cycle(
    session: AsyncSession, ctx: OrgContext, row: ContentProduction, problems: Sequence[str]
) -> ContentProduction:
    """Back to its writer with the problems, or, after the last cycle, to a person."""
    if row.cycles >= MAX_PRODUCTION_CYCLES:
        why = f"{row.cycles} versions failed their review. Last problems: " + "; ".join(problems)
        return await _close(session, ctx, row, "escalated", why[:1000])
    version = await session.get(MasterContent, row.master_content_id)
    run = None if version is None else await session.get(AgentExecution, version.agent_execution_id)
    if version is None or run is None:
        raise not_found("master content")
    note = ("Revise: " + "; ".join(problems))[:2000]
    await master.move(
        session,
        _writer(run),
        row.brand_id,
        version.id,
        target="draft",
        note=note,
        now=datetime.now(UTC),
    )
    row.status = "writing"
    await session.flush()
    return row


async def _run_output(
    session: AsyncSession, row: ContentProduction, execution_id: UUID, contract: str
) -> AgentExecution:
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != row.brand_id:
        raise not_found("agent execution")
    if run.status != "succeeded" or run.output_contract != contract or run.output is None:
        raise ProblemError(422, "no_output", "the run gave no usable answer")
    return run


async def record_copy(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, execution_id: UUID
) -> ContentProduction:
    """Keeps the copywriter's version from its stored run, in the run's name, and sends it
    to QA. The same run again finds its version."""
    row = await _locked(session, production_id)
    if row.status != "writing":
        return row
    current = (
        None
        if row.master_content_id is None
        else await session.get(MasterContent, row.master_content_id)
    )
    if current is not None and current.agent_execution_id == execution_id:
        return row
    if row.cycles >= MAX_PRODUCTION_CYCLES:
        raise ProblemError(409, "no_cycles_left", "this production has used its cycles")
    run = await _run_output(session, row, execution_id, COPY_CONTRACT)
    copy = MasterCopy.model_validate(run.output)
    writer = _writer(run)
    based_on = current.id if current is not None and current.status == "draft" else None
    version = await master.create(
        session,
        writer,
        row.brand_id,
        row.brief_id,
        master.Content(
            concept=copy.concept,
            headline=copy.headline,
            core_message=copy.core_message,
            body=copy.body,
            claim_ids=tuple(copy.claim_ids),
            cta=copy.cta,
        ),
        based_on_id=based_on,
    )
    row.cycles += 1
    row.master_content_id = version.id
    await session.flush()
    await master.move(
        session, writer, row.brand_id, version.id, target="in_qa", note=None, now=datetime.now(UTC)
    )
    await audit.record(
        session,
        ctx,
        "content_production.written",
        "content_production",
        row.id,
        {
            "cycle": row.cycles,
            "master_content_id": str(version.id),
            "agent_execution_id": str(run.id),
        },
    )
    if await qa.passed(session, "master_content", version.id):
        row.status = "reviewing"
        await session.flush()
        return row
    failed = await _newest_failed(session, version.id)
    return await _failed_cycle(session, ctx, row, [] if failed is None else problems_of(failed))


async def record_review(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, execution_id: UUID
) -> ContentProduction:
    """Keeps a QA team reviewer's review of the newest version (the Brand Guardian's, then
    the content critic's): passed, the next reviewer reads it, or, after the last, the
    version waits in QA for a person; failed, the cycle failed."""
    row = await _locked(session, production_id)
    if row.status != "reviewing" or row.master_content_id is None:
        return row
    review = await qa_team.record(
        session, ctx, row.brand_id, "master_content", row.master_content_id, execution_id
    )
    if review.outcome == "passed":
        if await qa_team.next_reviewer(session, "master_content", row.master_content_id):
            return row
        return await _close(session, ctx, row, "ready", None)
    return await _failed_cycle(session, ctx, row, problems_of(review))


async def go_without_review(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, why: str
) -> ContentProduction:
    """No reviewer could review the version (none active, or the one asked gave no
    answer): it waits in QA for a person, who decides without that review."""
    row = await _locked(session, production_id)
    if row.status != "reviewing":
        return row
    return await _close(session, ctx, row, "ready", why[:1000])


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, production_id: UUID, reason: str
) -> ContentProduction:
    row = await _locked(session, production_id)
    if row.status not in OPEN_PRODUCTION:
        return row
    return await _close(session, ctx, row, "failed", reason[:1000])
