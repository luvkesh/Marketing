"""The business draft workflow's steps (setup pre-fill; ``BusinessDraft`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it drafting and adds the
   business profiler's task with the site read's pages and what the scan read in code.
   Without an active agent version the request fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tools.
3. ``record`` keeps the agent's answer (mos.research.business_drafts) for setup to show
   filled in. The instance ends in ``qa_review`` (the person checks the answers in setup),
   or ``cancelled`` with the reason when the request failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import BusinessProfileProposal
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import BusinessDraftRunRequest, ProfileDraftStep
from mos.research import business_drafts
from mos.research.models import OPEN_PROFILE_DRAFT, ResearchBusinessDraft
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "business_draft"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "draft"
NO_PROFILER: Final = (
    "The business profiler has no active version yet: it needs a passing evaluation before "
    "it can write setup answers."
)
NO_ANSWER: Final = "The business profiler gave no usable answer."
NO_INPUT: Final = "The site's pages do not fit the business profiler's input."


def _done(row: ResearchBusinessDraft) -> ProfileDraftStep:
    return ProfileDraftStep(next="done", status=row.status, reason=row.reason)


async def _draft(session: AsyncSession, draft_id: UUID) -> ResearchBusinessDraft:
    row = await session.get(ResearchBusinessDraft, draft_id)
    if row is None:
        raise not_found("business draft")
    return row


async def _end(
    session: AsyncSession, ctx: OrgContext, row: ResearchBusinessDraft
) -> ProfileDraftStep:
    """Leaves the instance for people to decide, or cancelled when there is nothing."""
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status == "failed":
                why = workflow.Evidence(reason=(row.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
            else:
                await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: ResearchBusinessDraft, reason: str
) -> ProfileDraftStep:
    row = await business_drafts.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: BusinessDraftRunRequest, run_ref: str
) -> ProfileDraftStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _draft(session, request.draft_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_PROFILE_DRAFT:
            return ProfileDraftStep(next="draft", task_id=task.id, status=row.status)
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
        trigger_ref=f"business_draft:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await business_drafts.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(business_drafts.PROFILER)
    except ValueError:
        return await _fail(session, ctx, row, NO_PROFILER)
    try:
        payload = await business_drafts.profiler_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return ProfileDraftStep(next="draft", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: BusinessDraftRunRequest, task_id: UUID
) -> ProfileDraftStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _draft(session, request.draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        return _done(row)
    task = await session.get(Task, task_id)
    if task is None:
        raise not_found("task")
    execution = await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task.id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )
    if execution is None:
        why = task.state_reason or NO_ANSWER
        return await _fail(session, ctx, row, f"The business profiler could not answer. {why}")
    output = BusinessProfileProposal.model_validate(execution.output)
    issues = list((execution.validation or {}).get("issues", []))
    row = await business_drafts.record_answer(
        session, ctx, row.id, execution.id, output, issues, datetime.now(UTC)
    )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: BusinessDraftRunRequest, reason: str
) -> ProfileDraftStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _draft(session, request.draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        return _done(row)
    return await _fail(session, ctx, row, reason)
