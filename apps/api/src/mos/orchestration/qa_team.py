"""The QA team workflow's steps (backlog Q.1.3; ``QaTeam`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the run, runs the checks on the version
   again (``mos.creative.qa_team.start``) and, when they passed, adds the first reviewer's
   task with what it reads.
2. Each reviewer runs as an ``AgentTask`` workflow, one after another.
3. ``reviewed`` keeps its verdict as an AI review of the version (or that it could not read
   it) and adds the next reviewer's task; after the last, the run is done and the instance
   ends in ``qa_review``: people decide on the version. The team never changes it.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import auto_posts, qa_team
from mos.creative.models import OPEN_QA_TEAM_RUN, MasterContent, QaTeamRun
from mos.orchestration import agent_tasks
from mos.orchestration.types import QaTeamRunRequest, QaTeamStep
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "qa_team"
DEFINITION_VERSION: Final = 1
NO_ANSWER: Final = "It gave no usable review."
NO_INPUT: Final = "The version does not fit its input."
NOT_ACTIVE: Final = "It has no active version."


def _done(row: QaTeamRun) -> QaTeamStep:
    return QaTeamStep(next="done", status=row.status, reason=row.reason)


async def _run(session: AsyncSession, run_id: UUID) -> QaTeamRun:
    row = await session.get(QaTeamRun, run_id)
    if row is None:
        raise not_found("QA team run")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: QaTeamRun) -> QaTeamStep:
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status == "failed":
                why = workflow.Evidence(reason=(row.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
            else:  # the version waits in QA for people
                await workflow.transition(session, ctx, instance, "qa_review")
    if row.status == "done" and row.subject_type == "master_content":
        # A post written ahead goes on to its channel post now (mos.creative.ahead).
        master = await session.get(MasterContent, row.version_id)
        if master is not None:
            await auto_posts.after_written(session, row.brand_id, master.calendar_entry_id)
    return _done(row)


async def _next(
    session: AsyncSession, ctx: OrgContext, instance: WorkflowInstance, row: QaTeamRun
) -> QaTeamStep:
    """The next reviewer's task, or the end of the run."""
    while row.status == "working":
        agent_id = qa_team.pending(row)
        if agent_id is None:
            row = await qa_team.finish(session, ctx, row.id)
            break
        key = qa_team.task_key(agent_id, row.id)
        existing = await session.scalar(
            select(Task).where(Task.workflow_instance_id == instance.id, Task.key == key)
        )
        if existing is not None:
            return QaTeamStep(next="review", task_id=existing.id, status=row.status)
        try:
            definition = agent_tasks.definition_for(agent_id)
            payload = await qa_team.request_for(
                session, row.brand_id, row.subject_type, row.version_id, agent_id
            )
            task = await agent_tasks.add_agent_task(
                session, ctx, instance, key=key, agent_key=definition.ref, payload=payload
            )
        except InputContractError:
            row = await qa_team.reviewed(session, ctx, row.id, agent_id, None, NO_INPUT)
            continue
        except ValueError:
            row = await qa_team.reviewed(session, ctx, row.id, agent_id, None, NOT_ACTIVE)
            continue
        except ProblemError as problem:
            row = await qa_team.reviewed(session, ctx, row.id, agent_id, None, problem.title)
            continue
        for state in ("planned", "assigned"):
            await workflow.transition(session, ctx, task, state)
        return QaTeamStep(next="review", task_id=task.id, status=row.status)
    return await _end(session, ctx, row)


async def _instance(session: AsyncSession, row: QaTeamRun) -> WorkflowInstance:
    instance = (
        None
        if row.workflow_instance_id is None
        else await session.get(WorkflowInstance, row.workflow_instance_id)
    )
    if instance is None:
        raise not_found("workflow instance")
    return instance


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: QaTeamRunRequest, run_ref: str
) -> QaTeamStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _run(session, request.run_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        if row.status not in OPEN_QA_TEAM_RUN:
            return _done(row)
        return await _next(session, ctx, existing, row)
    if row.status != "requested":
        return _done(row)
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=row.brand_id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type="event",
        trigger_ref=f"qa_team_run:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await qa_team.start(session, ctx, row.id, instance.id)
    return await _next(session, ctx, instance, row)


async def reviewed(
    session: AsyncSession, ctx: OrgContext, request: QaTeamRunRequest, task_id: UUID
) -> QaTeamStep:
    """Keeps one reviewer's verdict and says what runs next."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_QA_TEAM_RUN:
        return _done(row)
    task = await session.get(Task, task_id)
    if task is None or task.agent_key is None:
        raise not_found("task")
    agent_id = task.agent_key.partition("@")[0]
    execution = await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task.id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )
    if execution is None:
        why = task.state_reason or NO_ANSWER
        row = await qa_team.reviewed(session, ctx, row.id, agent_id, None, why)
    else:
        try:
            row = await qa_team.reviewed(session, ctx, row.id, agent_id, execution.id)
        except ProblemError as problem:  # the version moved on meanwhile
            row = await qa_team.reviewed(session, ctx, row.id, agent_id, None, problem.title)
    return await _next(session, ctx, await _instance(session, row), row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: QaTeamRunRequest, reason: str
) -> QaTeamStep:
    """The workflow itself failed: the run stops, so a person can ask again."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_QA_TEAM_RUN:
        return _done(row)
    row = await qa_team.finish(session, ctx, row.id, reason=reason, failed=True)
    return await _end(session, ctx, row)
