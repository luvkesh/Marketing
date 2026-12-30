"""The content production workflow's steps (backlog 4.1.4; ``ContentProduction`` in
workflows.py). What a cycle keeps, and when it fails or escalates, is decided in
``mos.creative.production``; these steps open the workflow instance and give the agents
their tasks.

1. ``prepare`` opens a ``workflow_instance`` for the requested production and adds the
   copywriter's first task with the brief. Without an active copywriter version (it needs a
   passing evaluation first) the production fails at once, saying so.
2. The copywriter runs as an ``AgentTask`` workflow.
3. ``written`` keeps its version, which runs the QA checks. When they fail, the copywriter's
   task goes back (``revision_required``) and the next cycle's task carries the version and
   what failed; when they pass, the QA team reads it (``mos.creative.qa_team``): the Brand
   Guardian, then the content critic, each as its own task, while they are active.
4. ``reviewed`` keeps each reviewer's verdict as an AI review. A failed review moves the
   copywriter's task as that reviewer's run (revision_required or rejected) and starts the
   next cycle; when the last reviewer passes it, the task is approved. The third failed
   cycle escalates to a person.
5. The instance ends in ``qa_review`` (people decide on the version) or, when the production
   failed, ``cancelled`` with the reason.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from typing import Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agent_context import builder
from mos.agents.contracts import CopyBrief, CopyClaim, CopyFact, CopyRequest
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.audience.models import AudienceSegment
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import auto_posts, claims, inspirations, qa_team
from mos.creative import production as svc
from mos.creative.models import (
    OPEN_PRODUCTION,
    ContentBrief,
    ContentProduction,
    MasterContent,
    QaReview,
)
from mos.objectives.models import BusinessObjective
from mos.orchestration import agent_tasks
from mos.orchestration.types import ContentProductionRunRequest, ContentProductionStep
from mos.planning.calendar import local_of
from mos.planning.models import CalendarEntry
from mos.tenancy.models import Brand
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "content_production"
DEFINITION_VERSION: Final = 1
GUARDIAN: Final = qa_team.GUARDIAN
NO_WRITER: Final = (
    "The copywriter has no active version yet: it needs a passing evaluation before it can write."
)
NO_INPUT: Final = "What the copywriter needs does not fit its input contract."
NO_GUARDIAN: Final = "No Brand Guardian could review the version: a person decides without it."
NO_REVIEWER: Final = "No AI reviewer could read the version: a person decides without it."
MAX_FACTS: Final = 50


def _done(row: ContentProduction) -> ContentProductionStep:
    return ContentProductionStep(
        next="done", status=row.status, cycles=row.cycles, reason=row.reason
    )


async def _row(session: AsyncSession, production_id: UUID) -> ContentProduction:
    row = await session.get(ContentProduction, production_id)
    if row is None:
        raise not_found("content production")
    return row


async def _instance(session: AsyncSession, row: ContentProduction) -> WorkflowInstance | None:
    if row.workflow_instance_id is None:
        return None
    return await session.get(WorkflowInstance, row.workflow_instance_id, with_for_update=True)


async def _tasks(session: AsyncSession, instance_id: UUID) -> dict[str, Task]:
    rows = await session.scalars(select(Task).where(Task.workflow_instance_id == instance_id))
    return {t.key: t for t in rows}


async def _output(session: AsyncSession, task_id: UUID) -> AgentExecution | None:
    """The task's latest successful run, if the agent produced an output."""
    return await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task_id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )


async def _assigned(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    key: str,
    agent_key: str,
    payload: BaseModel,
) -> Task:
    existing = (await _tasks(session, instance.id)).get(key)
    if existing is not None:
        return existing
    task = await agent_tasks.add_agent_task(
        session, ctx, instance, key=key, agent_key=agent_key, payload=payload
    )
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return task


async def _end(
    session: AsyncSession, ctx: OrgContext, row: ContentProduction
) -> ContentProductionStep:
    """Leaves the instance for people to decide on the version, or cancelled on failure."""
    instance = await _instance(session, row)
    if instance is not None and instance.state == "in_progress":
        if row.status == "failed":
            why = workflow.Evidence(reason=(row.reason or row.status)[:500])
            await workflow.transition(session, ctx, instance, "cancelled", why)
        else:
            await workflow.transition(session, ctx, instance, "qa_review")
    if row.status == "ready":
        # A post written ahead goes on to its channel post now (mos.creative.ahead).
        brief = await session.get(ContentBrief, row.brief_id)
        if brief is not None:
            await auto_posts.after_written(session, row.brand_id, brief.calendar_entry_id)
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: ContentProduction, reason: str
) -> ContentProductionStep:
    row = await svc.mark_failed(session, ctx, row.id, reason)
    return await _end(session, ctx, row)


async def copy_input(session: AsyncSession, row: ContentProduction) -> CopyRequest:
    """The brief as the copywriter reads it, with the claims it may use (their required
    disclosures included), the confirmed facts and, after a failed cycle, what to revise."""
    brief = await session.get(ContentBrief, row.brief_id)
    entry = None if brief is None else await session.get(CalendarEntry, brief.calendar_entry_id)
    brand = await session.get(Brand, row.brand_id)
    if brief is None or entry is None or brand is None:
        raise not_found("brief")
    objective = await session.get(BusinessObjective, brief.objective_id)
    segment = (
        None
        if brief.audience_segment_id is None
        else await session.get(AudienceSegment, brief.audience_segment_id)
    )
    audience = None
    if segment is not None:
        audience = segment.name + (f": {segment.description}" if segment.description else "")
    planned_day = local_of(entry).date()
    today = await claims.today(session, row.brand_id)
    refused = {
        u.claim_id
        for u in await claims.unusable(
            session, row.brand_id, list(brief.claim_ids), planned_day=planned_day, today=today
        )
    }
    named = await claims.by_id(session, set(brief.claim_ids))
    usable = [named[c] for c in brief.claim_ids if c in named and c not in refused]
    facts = await builder.confirmed_facts(session, row.brand_id, today)
    covers = await inspirations.for_writer(session, brief.inspiration_ids)
    return CopyRequest(
        brand_name=brand.name[:200],
        language=brand.default_language,
        brief=CopyBrief(
            topic=brief.topic,
            objective=(objective.name if objective is not None else brief.kpi_key)[:200],
            kpi_key=brief.kpi_key,
            channel=brief.channel,
            format=brief.format,
            audience=None if audience is None else audience[:1_000],
            key_messages=list(brief.key_messages),
            cta=brief.cta,
            notes=_notes(brief.notes, covers),
            planned_day=planned_day,
        ),
        claims=[
            CopyClaim(
                claim_id=c.id,
                text=(
                    c.claim_text + (f" Required disclosure: {c.disclosure}" if c.disclosure else "")
                )[:2_000],
            )
            for c in usable
        ],
        facts=[CopyFact(key=f.title[:100], value=f.text[:2_000]) for f in facts[:MAX_FACTS]],
        revise=await svc.revision(session, row),
    )


def _notes(notes: str | None, covers: str | None) -> str | None:
    """The brief's notes for the writer, with the inspirations it must cover first, so a
    long note never cuts them off."""
    parts = [p for p in (covers, notes) if p]
    return "\n\n".join(parts)[:4_000] if parts else None


async def _write(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, row: ContentProduction
) -> ContentProductionStep:
    """The copywriter's next cycle, as a task."""
    try:
        definition = agent_tasks.definition_for(svc.WRITER)
    except ValueError:
        return await _fail(session, ctx, row, NO_WRITER)
    try:
        payload = await copy_input(session, row)
        task = await _assigned(
            session, ctx, instance, f"write-{row.cycles + 1}", definition.ref, payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    return ContentProductionStep(
        next="write", task_id=task.id, status=row.status, cycles=row.cycles
    )


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: ContentProductionRunRequest, run_ref: str
) -> ContentProductionStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _row(session, request.production_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        first = (await _tasks(session, existing.id)).get("write-1")
        if first is not None and row.status in OPEN_PRODUCTION:
            return ContentProductionStep(next="write", task_id=first.id, status=row.status)
        return _done(row)
    if row.status != "requested":
        return _done(row)
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=row.brand_id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type="event",
        trigger_ref=f"content_production:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await svc.start(session, ctx, row.id, instance.id)
    return await _write(session, ctx, instance, row)


async def _send_back(
    session: AsyncSession, ctx: OrgContext, task: Task, problems: list[str]
) -> None:
    """Code found the problems, so the system sends the copywriter's task back."""
    if task.state == "qa_review":
        why = workflow.Evidence(reason=("; ".join(problems) or "QA checks failed")[:500])
        await workflow.transition(session, ctx, task, "revision_required", why)


async def written(
    session: AsyncSession,
    ctx: OrgContext,
    request: ContentProductionRunRequest,
    task_id: UUID,
) -> ContentProductionStep:
    """Keeps the copywriter's version and says what runs next."""
    row = await _row(session, request.production_id)
    if row.status != "writing":
        return _done(row)
    task = await session.get(Task, task_id, with_for_update=True)
    instance = await _instance(session, row)
    if task is None or instance is None:
        raise not_found("task")
    run = await _output(session, task.id)
    if run is None:
        why = task.state_reason or "It gave no usable copy."
        return await _fail(session, ctx, row, f"The copywriter could not write the copy. {why}")
    try:
        row = await svc.record_copy(session, ctx, row.id, run.id)
    except ProblemError as problem:
        return await _fail(
            session, ctx, row, f"The copywriter's version was refused: {problem.title}"
        )

    if row.status == "reviewing" and row.master_content_id is not None:
        return await _review_next(session, ctx, instance, row)

    version = (
        None
        if row.master_content_id is None
        else await session.get(MasterContent, row.master_content_id)
    )
    await _send_back(session, ctx, task, [version.decision_note or ""] if version else [])
    if row.status == "writing":
        return await _write(session, ctx, instance, row)
    return await _end(session, ctx, row)


async def _review_next(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, row: ContentProduction
) -> ContentProductionStep:
    """The QA team's next reviewer of the newest version, as a task; with none left (or none
    that can read it), the version waits in QA for a person."""
    version_id = row.master_content_id
    assert version_id is not None  # noqa: S101 (reviewing names its version)
    reviewer = await qa_team.next_reviewer(session, "master_content", version_id)
    if reviewer is None:
        row = await svc.go_without_review(session, ctx, row.id, NO_GUARDIAN)
        return await _end(session, ctx, row)
    try:
        asked = await qa_team.request_for(
            session, row.brand_id, "master_content", version_id, reviewer
        )
        task = await _assigned(
            session, ctx, instance, qa_team.task_key(reviewer, row.cycles), reviewer, asked
        )
    except ValueError as problem:  # InputContractError is one too
        # No active version of the reviewer, or the version does not fit its input.
        missing = not isinstance(problem, InputContractError) and reviewer == GUARDIAN
        row = await svc.go_without_review(
            session, ctx, row.id, NO_GUARDIAN if missing else NO_REVIEWER
        )
        return await _end(session, ctx, row)
    return ContentProductionStep(
        next="review", task_id=task.id, status=row.status, cycles=row.cycles
    )


async def _verdict(
    session: AsyncSession,
    writer_run: UUID | None,
    reviewed: AgentExecution,
    review: QaReview,
    *,
    last: bool,
) -> None:
    """Moves the copywriter's task as the reviewing agent, never the writer, so the state
    history shows who decided (as in the weekly review): sent back when the review failed,
    approved when the last reviewer passed it."""
    drafted = None if writer_run is None else await session.get(AgentExecution, writer_run)
    if drafted is None or drafted.task_id is None:
        return
    task = await session.get(Task, drafted.task_id, with_for_update=True)
    if task is None or task.state != "qa_review":
        return
    if review.outcome == "passed" and not last:
        return
    reviewer = OrgContext(org_id=task.organization_id, actor_type="agent", actor_id=reviewed.id)
    check = review.checks[0] if review.checks else {}
    problems = "; ".join(f"{f.get('severity')}: {f.get('rule')}" for f in check.get("findings", []))
    who = "Content review" if reviewed.agent_id == qa_team.CRITIC else "Brand review"
    match check.get("verdict"):
        case "pass" if review.outcome == "passed":
            await workflow.transition(session, reviewer, task, "approved")
        case "reject":
            why = workflow.Evidence(reason=f"{who} rejected it: {problems}"[:500])
            await workflow.transition(session, reviewer, task, "rejected", why)
        case _:
            why = workflow.Evidence(reason=f"{who}: {problems or 'not good enough yet'}"[:500])
            await workflow.transition(session, reviewer, task, "revision_required", why)


async def reviewed(
    session: AsyncSession,
    ctx: OrgContext,
    request: ContentProductionRunRequest,
    task_id: UUID,
) -> ContentProductionStep:
    """Keeps a QA team reviewer's verdict and says what runs next."""
    row = await _row(session, request.production_id)
    if row.status != "reviewing" or row.master_content_id is None:
        return _done(row)
    instance = await _instance(session, row)
    task = await session.get(Task, task_id)
    if instance is None or task is None:
        raise not_found("task")
    run = await _output(session, task.id)
    if run is None:
        why = f"{NO_REVIEWER} {task.state_reason or ''}".strip()
        row = await svc.go_without_review(session, ctx, row.id, why)
        return await _end(session, ctx, row)
    version = await session.get(MasterContent, row.master_content_id)
    row = await svc.record_review(session, ctx, row.id, run.id)
    review = await session.scalar(select(QaReview).where(QaReview.agent_execution_id == run.id))
    if review is not None:
        writer = None if version is None else version.agent_execution_id
        await _verdict(session, writer, run, review, last=row.status != "reviewing")
    if row.status == "reviewing":
        return await _review_next(session, ctx, instance, row)
    if row.status == "writing":
        return await _write(session, ctx, instance, row)
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: ContentProductionRunRequest, reason: str
) -> ContentProductionStep:
    """The workflow itself failed: the production stops, so a person can ask again."""
    row = await _row(session, request.production_id)
    if row.status not in OPEN_PRODUCTION:
        return _done(row)
    return await _fail(session, ctx, row, reason)
