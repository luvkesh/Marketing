"""The trend scout workflow's steps (``TrendScout`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it scouting and adds the
   trend scout's task with what the brand is, where it sells, today's date and the festivals
   and seasons the app already shows. Without an active agent version the request fails at
   once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with no tools: no source is read.
3. ``record`` keeps the items it named (mos.research.trend_scouts) for the Studio to show as
   suggestions. The instance ends in ``qa_review`` (a person checks each item before using
   it), or ``cancelled`` with the reason when the request failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import TrendScoutFindings
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import claims
from mos.orchestration import agent_tasks
from mos.orchestration.types import ProfileDraftStep, TrendScoutRunRequest
from mos.research import trend_scouts
from mos.research.models import OPEN_TREND_SCOUT, TrendScout
from mos.seasons import service as seasons
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "trend_scout"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "scout"
NO_SCOUT: Final = (
    "The trend scout has no active version yet: it needs a passing evaluation before it can "
    "name events and trends."
)
NO_ANSWER: Final = "The trend scout gave no usable answer."
NO_INPUT: Final = "The brand's details do not fit the trend scout's input."


def _done(row: TrendScout) -> ProfileDraftStep:
    return ProfileDraftStep(next="done", status=row.status, reason=row.reason)


async def _draft(session: AsyncSession, scout_id: UUID) -> TrendScout:
    row = await session.get(TrendScout, scout_id)
    if row is None:
        raise not_found("trend scout")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: TrendScout) -> ProfileDraftStep:
    """Leaves the instance for people to decide, or cancelled when there is nothing."""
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
    session: AsyncSession, ctx: OrgContext, row: TrendScout, reason: str
) -> ProfileDraftStep:
    row = await trend_scouts.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: TrendScoutRunRequest, run_ref: str
) -> ProfileDraftStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _draft(session, request.scout_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_TREND_SCOUT:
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
        trigger_ref=f"trend_scout:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await trend_scouts.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(trend_scouts.SCOUT)
    except ValueError:
        return await _fail(session, ctx, row, NO_SCOUT)
    try:
        today = await claims.today(session, row.brand_id)
        known = [u.event.name for u in await seasons.upcoming(session, row.brand_id, today)]
        payload = await trend_scouts.scout_input(session, row, today, known)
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
    session: AsyncSession, ctx: OrgContext, request: TrendScoutRunRequest, task_id: UUID
) -> ProfileDraftStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _draft(session, request.scout_id)
    if row.status not in OPEN_TREND_SCOUT:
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
        return await _fail(session, ctx, row, f"The trend scout could not answer. {why}")
    output = TrendScoutFindings.model_validate(execution.output)
    issues = list((execution.validation or {}).get("issues", []))
    row = await trend_scouts.record(
        session, ctx, row.id, execution.id, output, issues, datetime.now(UTC)
    )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: TrendScoutRunRequest, reason: str
) -> ProfileDraftStep:
    """The workflow itself failed: the run stops, so a person can ask again."""
    row = await _draft(session, request.scout_id)
    if row.status not in OPEN_TREND_SCOUT:
        return _done(row)
    return await _fail(session, ctx, row, reason)
