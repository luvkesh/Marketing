"""The draft notes workflow's steps (backlog R.1.3; ``DraftNotes`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the ask, marks it working and adds the note
   editor's task with the draft's texts, claims and open notes. Without an active agent
   version (it needs a passing evaluation first) the ask fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow.
3. ``record`` keeps its answers (``mos.creative.note_runs.record_answer``): the changes as
   one new version in the run's name, sent for checks, and its replies on the notes; the
   QA team then reviews the new version (``mos.creative.qa_team.after_notes``). The
   instance ends in ``qa_review``, or ``cancelled`` with the reason when the ask failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from contextlib import suppress
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import note_runs, qa_team
from mos.creative.models import OPEN_NOTE_RUN, DraftNoteRun
from mos.orchestration import agent_tasks
from mos.orchestration.types import DraftNotesRunRequest, DraftNotesStep
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "draft_notes"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "edit"
NO_EDITOR: Final = (
    "The AI note editor has no active version yet: it needs a passing evaluation before it "
    "can handle notes."
)
NO_ANSWER: Final = "The AI note editor gave no usable answer."
NO_INPUT: Final = "The draft and its notes do not fit the note editor's input."


def _done(row: DraftNoteRun) -> DraftNotesStep:
    return DraftNotesStep(next="done", status=row.status, reason=row.reason)


async def _run(session: AsyncSession, run_id: UUID) -> DraftNoteRun:
    row = await session.get(DraftNoteRun, run_id)
    if row is None:
        raise not_found("note run")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: DraftNoteRun) -> DraftNotesStep:
    """Leaves the instance for people to read the answer, or cancelled when there is none."""
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status == "failed":
                why = workflow.Evidence(reason=(row.reason or "failed")[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
            else:  # its version, if it wrote one, waits in QA for people
                await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: DraftNoteRun, reason: str
) -> DraftNotesStep:
    row = await note_runs.mark_failed(session, ctx, row.id, reason)
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: DraftNotesRunRequest, run_ref: str
) -> DraftNotesStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _run(session, request.run_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_NOTE_RUN:
            return DraftNotesStep(next="edit", task_id=task.id, status=row.status)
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
        trigger_ref=f"draft_note_run:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await note_runs.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(note_runs.EDITOR)
    except ValueError:
        return await _fail(session, ctx, row, NO_EDITOR)
    try:
        payload = await note_runs.editor_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return DraftNotesStep(next="edit", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: DraftNotesRunRequest, task_id: UUID
) -> DraftNotesStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_NOTE_RUN:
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
        return await _fail(session, ctx, row, f"The AI could not handle the notes. {why}")
    row = await note_runs.record_answer(session, ctx, row.id, execution.id)
    # The QA team reviews the version the AI wrote (backlog Q.1.3); when the version moved
    # on meanwhile, people decide on it as it is.
    with suppress(ProblemError):
        await qa_team.after_notes(session, ctx, row)
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: DraftNotesRunRequest, reason: str
) -> DraftNotesStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _run(session, request.run_id)
    if row.status not in OPEN_NOTE_RUN:
        return _done(row)
    return await _fail(session, ctx, row, reason)
