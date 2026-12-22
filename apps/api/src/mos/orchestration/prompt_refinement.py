"""The prompt writer workflow's steps (``PromptRefinement`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it working and adds the
   prompt writer's task with the person's words and what the text box is for. Without an
   active agent version the request fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with no tools: nothing is read.
3. ``record`` keeps its instruction (mos.creative.prompt_refinements) for the text box to
   offer. The instance ends in ``qa_review`` (the person keeps the instruction or not), or
   ``cancelled`` with the reason when the request failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import PromptRewrite
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import prompt_refinements
from mos.creative.models import OPEN_PROMPT_REFINEMENT, PromptRefinement
from mos.orchestration import agent_tasks
from mos.orchestration.types import ProfileDraftStep, PromptRefinementRunRequest
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "prompt_refinement"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "rewrite"
NO_WRITER: Final = (
    "The prompt writer has no active version yet: it needs a passing evaluation before it can "
    "rewrite prompts."
)
NO_ANSWER: Final = "The prompt writer gave no usable answer."
NO_INPUT: Final = "The words do not fit the prompt writer's input."


def _done(row: PromptRefinement) -> ProfileDraftStep:
    return ProfileDraftStep(next="done", status=row.status, reason=row.reason)


async def _row(session: AsyncSession, refinement_id: UUID) -> PromptRefinement:
    row = await session.get(PromptRefinement, refinement_id)
    if row is None:
        raise not_found("prompt refinement")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: PromptRefinement) -> ProfileDraftStep:
    """Leaves the instance for the person to decide, or cancelled when there is nothing."""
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
    session: AsyncSession, ctx: OrgContext, row: PromptRefinement, reason: str
) -> ProfileDraftStep:
    row = await prompt_refinements.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: PromptRefinementRunRequest, run_ref: str
) -> ProfileDraftStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _row(session, request.refinement_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_PROMPT_REFINEMENT:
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
        trigger_ref=f"prompt_refinement:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await prompt_refinements.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(prompt_refinements.WRITER)
    except ValueError:
        return await _fail(session, ctx, row, NO_WRITER)
    try:
        payload = await prompt_refinements.writer_input(session, row)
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
    session: AsyncSession, ctx: OrgContext, request: PromptRefinementRunRequest, task_id: UUID
) -> ProfileDraftStep:
    """Keeps the writer's instruction, or fails the request with the reason it has none."""
    row = await _row(session, request.refinement_id)
    if row.status not in OPEN_PROMPT_REFINEMENT:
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
        return await _fail(session, ctx, row, f"The prompt writer could not answer. {why}")
    output = PromptRewrite.model_validate(execution.output)
    row = await prompt_refinements.record(
        session, ctx, row.id, execution.id, output, datetime.now(UTC)
    )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: PromptRefinementRunRequest, reason: str
) -> ProfileDraftStep:
    """The workflow itself failed: the person's words stay, and they can press Refine again."""
    row = await _row(session, request.refinement_id)
    if row.status not in OPEN_PROMPT_REFINEMENT:
        return _done(row)
    return await _fail(session, ctx, row, reason)
