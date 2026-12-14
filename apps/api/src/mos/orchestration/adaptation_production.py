"""The adaptation production workflow's steps (backlog 4.2.2; ``AdaptationProduction`` in
workflows.py). What a cycle keeps, and when it fails or escalates, is decided in
``mos.creative.adaptation_production``; these steps open the workflow instance and give the
agents their tasks.

1. ``prepare`` opens a ``workflow_instance`` for the requested production and adds the
   social writer's first task: the approved master content, its claims with their required
   disclosures, and each format to write with its limits. Without an active social writer
   version (it needs a passing evaluation first) the production fails at once, saying so.
2. The social writer runs as an ``AgentTask`` workflow, adapting every format still to
   write in one run.
3. ``written`` keeps its adaptations, which run the QA checks. Each one that passed them goes
   to the Brand Guardian, one task at a time (``qa.ai_request``); ``reviewed`` keeps each
   verdict as the AI review.
4. When a cycle ends with formats still to write, the social writer's task goes back
   (``revision_required``) and the next cycle's task carries only those formats, with their
   earlier text and what failed; the third cycle escalates to a person. A cycle where every
   format passed moves the task to approved as the last reviewing run.
5. The instance ends in ``qa_review`` (people decide on the adaptations) or, when the
   production failed, ``cancelled`` with the reason.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from typing import Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import AdaptationRequest, AdaptMaster, CopyClaim
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.audience.models import AudienceSegment
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import adaptation_production as svc
from mos.creative import adaptations, claims, formats, qa
from mos.creative.models import (
    OPEN_PRODUCTION,
    AdaptationProduction,
    ContentBrief,
    MasterContent,
)
from mos.orchestration import agent_tasks
from mos.orchestration.types import AdaptationProductionRunRequest, AdaptationProductionStep
from mos.tenancy.models import Brand
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "adaptation_production"
DEFINITION_VERSION: Final = 1
GUARDIAN: Final = "d5.brand_guardian"
NO_WRITER: Final = (
    "The social writer has no active version yet: it needs a passing evaluation before it can"
    " write."
)
NO_INPUT: Final = "What the social writer needs does not fit its input contract."
NO_GUARDIAN: Final = "No Brand Guardian could review the adaptation: a person decides without it."
REVIEW_PREFIX: Final = "review-"


def _done(row: AdaptationProduction) -> AdaptationProductionStep:
    return AdaptationProductionStep(
        next="done", status=row.status, cycles=row.cycles, reason=row.reason
    )


async def _row(session: AsyncSession, production_id: UUID) -> AdaptationProduction:
    row = await session.get(AdaptationProduction, production_id)
    if row is None:
        raise not_found("adaptation production")
    return row


async def _instance(session: AsyncSession, row: AdaptationProduction) -> WorkflowInstance | None:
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
    session: AsyncSession, ctx: OrgContext, row: AdaptationProduction
) -> AdaptationProductionStep:
    """Leaves the instance for people to decide on the adaptations, or cancelled on
    failure."""
    instance = await _instance(session, row)
    if instance is not None and instance.state == "in_progress":
        if row.status == "failed":
            why = workflow.Evidence(reason=(row.reason or row.status)[:500])
            await workflow.transition(session, ctx, instance, "cancelled", why)
        else:
            await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: AdaptationProduction, reason: str
) -> AdaptationProductionStep:
    row = await svc.mark_failed(session, ctx, row.id, reason)
    return await _end(session, ctx, row)


async def writer_input(session: AsyncSession, row: AdaptationProduction) -> AdaptationRequest:
    """The master content as the social writer reads it, with the claims it names (their
    required disclosures included), each format still to write with its limits and, after
    a failed cycle, the earlier text and what failed."""
    master = await session.get(MasterContent, row.master_content_id)
    brief = None if master is None else await session.get(ContentBrief, master.brief_id)
    brand = await session.get(Brand, row.brand_id)
    if master is None or brief is None or brand is None:
        raise not_found("master content")
    segment = (
        None
        if brief.audience_segment_id is None
        else await session.get(AudienceSegment, brief.audience_segment_id)
    )
    audience = None
    if segment is not None:
        audience = segment.name + (f": {segment.description}" if segment.description else "")
    named = await claims.by_id(session, set(master.claim_ids))
    targets = []
    for t in svc.to_write(row):
        limits = formats.limits(t["channel"], t["format"])
        if limits is None:
            raise ProblemError(422, "unknown_format", f"{svc.key_of(t)} is not a format")
        targets.append(adaptations.target_of(limits))
    return AdaptationRequest(
        brand_name=brand.name[:200],
        language=brand.default_language,
        audience=None if audience is None else audience[:1_000],
        master=AdaptMaster(
            concept=master.concept[:2_000],
            headline=master.headline[:200],
            core_message=master.core_message[:1_000],
            body=master.body[:20_000],
            cta=None if master.cta is None else master.cta[:200],
        ),
        claims=[
            CopyClaim(
                claim_id=c.id,
                text=(
                    c.claim_text + (f" Required disclosure: {c.disclosure}" if c.disclosure else "")
                )[:2_000],
            )
            for c in (named[i] for i in master.claim_ids if i in named)
        ],
        targets=targets,
        revise=await svc.revisions(session, row),
    )


async def _write(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, row: AdaptationProduction
) -> AdaptationProductionStep:
    """The social writer's next cycle, as a task."""
    try:
        definition = agent_tasks.definition_for(svc.WRITER)
    except ValueError:
        return await _fail(session, ctx, row, NO_WRITER)
    try:
        payload = await writer_input(session, row)
        task = await _assigned(
            session, ctx, instance, f"write-{row.cycles + 1}", definition.ref, payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    return AdaptationProductionStep(
        next="write", task_id=task.id, status=row.status, cycles=row.cycles
    )


async def _writer_task(
    session: AsyncSession, instance: WorkflowInstance, cycle: int
) -> Task | None:
    task = (await _tasks(session, instance.id)).get(f"write-{cycle}")
    if task is None:
        return None
    return await session.get(Task, task.id, with_for_update=True)


async def _cycle_ended(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    row: AdaptationProduction,
    reviewer: AgentExecution | None,
) -> None:
    """Moves the cycle's writing task: back with what failed, or approved as the last run
    that reviewed it (never the writer, never the system that made the task)."""
    task = await _writer_task(session, instance, row.cycles)
    if task is None or task.state != "qa_review":
        return
    failing = [t for t in row.targets if t["state"] == "pending"]
    if failing:
        reason = "; ".join(f"{svc.key_of(t)}: {', '.join(t['problems'][:2])}" for t in failing)
        why = workflow.Evidence(reason=reason[:500] or "Formats failed")
        await workflow.transition(session, ctx, task, "revision_required", why)
    elif reviewer is not None:
        by = OrgContext(org_id=task.organization_id, actor_type="agent", actor_id=reviewer.id)
        await workflow.transition(session, by, task, "approved")


async def _next(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    row: AdaptationProduction,
    reviewer: AgentExecution | None = None,
) -> AdaptationProductionStep:
    """What runs after a step: the guardian on the next adaptation that passed its checks,
    the writer's next cycle, or nothing."""
    while row.status == "reviewing":
        target = svc.next_review(row)
        if target is None:
            break
        adaptation_id = UUID(target["adaptation_id"])
        try:
            asked = await qa.ai_request(session, row.brand_id, "channel_adaptation", adaptation_id)
            guardian = await _assigned(
                session, ctx, instance, f"{REVIEW_PREFIX}{adaptation_id}", GUARDIAN, asked
            )
        except (ValueError, InputContractError):
            # No active Brand Guardian, or the adaptation does not fit its input.
            row = await svc.go_without_review(session, ctx, row.id, adaptation_id, NO_GUARDIAN)
            continue
        return AdaptationProductionStep(
            next="review", task_id=guardian.id, status=row.status, cycles=row.cycles
        )
    await _cycle_ended(session, ctx, instance, row, reviewer)
    if row.status == "writing":
        return await _write(session, ctx, instance, row)
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: AdaptationProductionRunRequest, run_ref: str
) -> AdaptationProductionStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _row(session, request.production_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        first = (await _tasks(session, existing.id)).get("write-1")
        if first is not None and row.status in OPEN_PRODUCTION:
            return AdaptationProductionStep(next="write", task_id=first.id, status=row.status)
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
        trigger_ref=f"adaptation_production:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await svc.start(session, ctx, row.id, instance.id)
    return await _write(session, ctx, instance, row)


async def written(
    session: AsyncSession,
    ctx: OrgContext,
    request: AdaptationProductionRunRequest,
    task_id: UUID,
) -> AdaptationProductionStep:
    """Keeps the social writer's adaptations and says what runs next."""
    row = await _row(session, request.production_id)
    if row.status != "writing":
        return _done(row)
    task = await session.get(Task, task_id)
    instance = await _instance(session, row)
    if task is None or instance is None:
        raise not_found("task")
    run = await _output(session, task.id)
    if run is None:
        why = task.state_reason or "It gave no usable adaptations."
        return await _fail(
            session, ctx, row, f"The social writer could not adapt the content. {why}"
        )
    try:
        row = await svc.record_adaptations(session, ctx, row.id, run.id)
    except ProblemError as problem:
        return await _fail(
            session, ctx, row, f"The social writer's adaptations were refused: {problem.title}"
        )
    return await _next(session, ctx, instance, row)


async def reviewed(
    session: AsyncSession,
    ctx: OrgContext,
    request: AdaptationProductionRunRequest,
    task_id: UUID,
) -> AdaptationProductionStep:
    """Keeps the guardian's verdict on one adaptation and says what runs next."""
    row = await _row(session, request.production_id)
    if row.status != "reviewing":
        return _done(row)
    instance = await _instance(session, row)
    task = await session.get(Task, task_id)
    if instance is None or task is None or not task.key.startswith(REVIEW_PREFIX):
        raise not_found("task")
    adaptation_id = UUID(task.key.removeprefix(REVIEW_PREFIX))
    run = await _output(session, task.id)
    if run is None:
        why = f"{NO_GUARDIAN} {task.state_reason or ''}".strip()
        row = await svc.go_without_review(session, ctx, row.id, adaptation_id, why)
    else:
        row = await svc.record_review(session, ctx, row.id, adaptation_id, run.id)
    return await _next(session, ctx, instance, row, run)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: AdaptationProductionRunRequest, reason: str
) -> AdaptationProductionStep:
    """The workflow itself failed: the production stops, so a person can ask again."""
    row = await _row(session, request.production_id)
    if row.status not in OPEN_PRODUCTION:
        return _done(row)
    return await _fail(session, ctx, row, reason)
