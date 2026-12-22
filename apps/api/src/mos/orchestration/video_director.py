"""The video director workflow's steps (``VideoDirector`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the project being planned and adds the
   director's task with the idea and the rules the plan keeps (mos.creative.video_director).
   Without an active agent version the plan fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with no tools.
3. ``record`` puts its plan in the project for the person to adjust. The instance ends in
   ``qa_review`` (a person checks the plan and presses Make), or ``cancelled`` with the
   reason when the director could not plan it.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import VideoDirectorPlan
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import video_director
from mos.orchestration import agent_tasks
from mos.orchestration.types import ProfileDraftStep, VideoDirectorRunRequest
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "video_director"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "plan"
NO_DIRECTOR: Final = (
    "The AI director has no active version yet: it needs a passing evaluation before it "
    "can plan videos. Write the plan yourself, or ask again later."
)
NO_ANSWER: Final = "The AI director gave no usable plan."
NO_INPUT: Final = "The video's details do not fit the AI director's input."


def _step(status: str, reason: str | None = None) -> ProfileDraftStep:
    return ProfileDraftStep(next="done", status=status, reason=reason)


async def _instance(session: AsyncSession, run_ref: str) -> WorkflowInstance | None:
    return await session.scalar(
        select(WorkflowInstance)
        .where(WorkflowInstance.temporal_workflow_id == run_ref)
        .with_for_update()
    )


async def _end(session: AsyncSession, ctx: OrgContext, run_ref: str, reason: str | None) -> None:
    instance = await _instance(session, run_ref)
    if instance is not None and instance.state == "in_progress":
        if reason is not None:
            why = workflow.Evidence(reason=reason[:500])
            await workflow.transition(session, ctx, instance, "cancelled", why)
        else:
            await workflow.transition(session, ctx, instance, "qa_review")


async def _fail(
    session: AsyncSession, ctx: OrgContext, project_id: UUID, run_ref: str, reason: str
) -> ProfileDraftStep:
    row = await video_director.mark_failed(session, ctx, project_id, reason)
    await _end(session, ctx, run_ref, reason)
    return _step(row.status, row.error_detail)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: VideoDirectorRunRequest, run_ref: str
) -> ProfileDraftStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await video_director.drafting(session, request.project_id)
    existing = await _instance(session, run_ref)
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status == video_director.DRAFTING:
            return ProfileDraftStep(next="draft", task_id=task.id, status=row.status)
        return _step(row.status, row.error_detail)
    if row.status != video_director.DRAFTING:
        return _step(row.status, row.error_detail)
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=row.brand_id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type="event",
        trigger_ref=f"video_project:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    try:
        definition = agent_tasks.definition_for(video_director.DIRECTOR)
    except ValueError:
        return await _fail(session, ctx, row.id, run_ref, NO_DIRECTOR)
    try:
        payload = await video_director.director_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row.id, run_ref, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row.id, run_ref, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return ProfileDraftStep(next="draft", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    request: VideoDirectorRunRequest,
    task_id: UUID,
    run_ref: str,
) -> ProfileDraftStep:
    """Puts the agent's plan in the project, or says why there is none."""
    row = await video_director.drafting(session, request.project_id)
    if row.status != video_director.DRAFTING:
        return _step(row.status, row.error_detail)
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
        return await _fail(
            session, ctx, row.id, run_ref, f"The AI director could not plan it. {why}"
        )
    plan = VideoDirectorPlan.model_validate(execution.output)
    row = await video_director.record(session, ctx, row.id, execution.id, plan)
    await _end(session, ctx, run_ref, None)
    return _step(row.status)


async def fail(
    session: AsyncSession,
    ctx: OrgContext,
    request: VideoDirectorRunRequest,
    reason: str,
    run_ref: str,
) -> ProfileDraftStep:
    """The workflow itself failed: the placeholder plan stays, so a person can go on."""
    return await _fail(session, ctx, request.project_id, run_ref, reason)
