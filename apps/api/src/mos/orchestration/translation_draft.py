"""The translation draft workflow's steps (backlog L.4; ``TranslationDraft`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the ask, marks it working and adds the
   translator's task with the original's texts, glossary, claims and market. Without an
   active agent version (it needs a passing evaluation first) the ask fails at once, saying
   so.
2. The agent runs as an ``AgentTask`` workflow.
3. ``record`` keeps its text (``mos.languages.drafts.record_draft``) as a version in the
   run's name, checked like any other. The instance ends in ``qa_review``, or ``cancelled``
   with the reason when the ask failed.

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
from mos.languages import drafts
from mos.languages.models import OPEN_TRANSLATION_RUN, TranslationRun
from mos.orchestration import agent_tasks
from mos.orchestration.types import TranslationDraftRequest, TranslationDraftStep
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "translation_draft"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "translate"
NO_TRANSLATOR: Final = (
    "The AI translator has no active version yet: it needs a passing evaluation before it "
    "can draft versions."
)
NO_ANSWER: Final = "The AI translator gave no usable draft."
NO_INPUT: Final = "The post does not fit the translator's input."


def _done(row: TranslationRun) -> TranslationDraftStep:
    return TranslationDraftStep(next="done", status=row.status, reason=row.reason)


async def _run(session: AsyncSession, run_id: UUID) -> TranslationRun:
    row = await session.get(TranslationRun, run_id)
    if row is None:
        raise not_found("translation run")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: TranslationRun) -> TranslationDraftStep:
    """Leaves the instance for people to read the answer, or cancelled when there is none."""
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status == "failed":
                why = workflow.Evidence(reason=(row.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
            else:  # its version waits for a person
                await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: TranslationRun, reason: str
) -> TranslationDraftStep:
    row = await drafts.mark_failed(session, ctx, row.id, reason)
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: TranslationDraftRequest, run_ref: str
) -> TranslationDraftStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _run(session, request.run_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_TRANSLATION_RUN:
            return TranslationDraftStep(next="translate", task_id=task.id, status=row.status)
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
        trigger_ref=f"translation_run:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await drafts.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(drafts.TRANSLATOR)
    except ValueError:
        return await _fail(session, ctx, row, NO_TRANSLATOR)
    try:
        payload = await drafts.translator_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return TranslationDraftStep(next="translate", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: TranslationDraftRequest, task_id: UUID
) -> TranslationDraftStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_TRANSLATION_RUN:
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
        return await _fail(session, ctx, row, f"The AI could not draft the version. {why}")
    row = await drafts.record_draft(session, ctx, row.id, execution.id)
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: TranslationDraftRequest, reason: str
) -> TranslationDraftStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_TRANSLATION_RUN:
        return _done(row)
    return await _fail(session, ctx, row, reason)
