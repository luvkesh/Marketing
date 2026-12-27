"""The opportunity suggestion workflow's steps (backlog 3.3.3; ``OpportunitySuggestion`` in
workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it analysing and adds
   the opportunity analyst's task with the findings, objectives, segments and open topics.
   Without an active agent version (it needs a passing evaluation first) the request fails
   at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tools.
3. ``record`` keeps the agent's answer on the request: its candidates wait there for people
   to accept or reject one by one (mos.opportunities.suggestions). The instance ends in
   ``qa_review``, or ``cancelled`` with the reason when the request failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import OpportunityCandidates
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.opportunities import suggestions
from mos.opportunities.models import OPEN_SUGGESTION, OpportunitySuggestion
from mos.orchestration import agent_tasks
from mos.orchestration.types import OpportunitySuggestionRunRequest, OpportunitySuggestionStep
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "opportunity_suggestion"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "analyse"
NO_ANALYST: Final = (
    "The opportunity analyst has no active version yet: it needs a passing evaluation before "
    "it can suggest opportunities."
)
NO_ANSWER: Final = "The opportunity analyst gave no usable answer."
NO_INPUT: Final = "The findings and links do not fit the opportunity analyst's input."


def _done(row: OpportunitySuggestion) -> OpportunitySuggestionStep:
    return OpportunitySuggestionStep(next="done", status=row.status, reason=row.reason)


async def _suggestion(session: AsyncSession, suggestion_id: UUID) -> OpportunitySuggestion:
    row = await session.get(OpportunitySuggestion, suggestion_id)
    if row is None:
        raise not_found("suggestion")
    return row


async def _end(
    session: AsyncSession, ctx: OrgContext, row: OpportunitySuggestion
) -> OpportunitySuggestionStep:
    """Leaves the instance for people to read the answer, or cancelled when there is none."""
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status == "failed":
                why = workflow.Evidence(reason=(row.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
                await agent_tasks.give_back(session, ctx, instance, agent_tasks.NOTHING_CAME)
            else:
                await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: OpportunitySuggestion, reason: str
) -> OpportunitySuggestionStep:
    row = await suggestions.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: OpportunitySuggestionRunRequest, run_ref: str
) -> OpportunitySuggestionStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _suggestion(session, request.suggestion_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_SUGGESTION:
            return OpportunitySuggestionStep(next="analyse", task_id=task.id, status=row.status)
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
        trigger_ref=f"opportunity_suggestion:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await suggestions.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(suggestions.ANALYST)
    except ValueError:
        return await _fail(session, ctx, row, NO_ANALYST)
    try:
        payload = await suggestions.analyst_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return OpportunitySuggestionStep(next="analyse", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: OpportunitySuggestionRunRequest, task_id: UUID
) -> OpportunitySuggestionStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _suggestion(session, request.suggestion_id)
    if row.status not in OPEN_SUGGESTION:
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
        return await _fail(session, ctx, row, f"The opportunity analyst could not answer. {why}")
    output = OpportunityCandidates.model_validate(execution.output)
    row = await suggestions.record_answer(
        session, ctx, row.id, execution.id, output, datetime.now(UTC)
    )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: OpportunitySuggestionRunRequest, reason: str
) -> OpportunitySuggestionStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _suggestion(session, request.suggestion_id)
    if row.status not in OPEN_SUGGESTION:
        return _done(row)
    return await _fail(session, ctx, row, reason)
