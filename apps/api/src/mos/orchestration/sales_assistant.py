"""The WhatsApp sales assistant workflow's steps (backlog S.1.2; ``SalesAssistant`` in
workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the customer's message, marks it answering
   and adds the assistant's task with the message, the chat so far and the catalog. A message
   that no longer needs an answer (a person dealt with it, the customer wrote again, the
   assistant was turned off) is skipped; without an active agent version it fails, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tool.
3. ``record`` keeps the answer and lets code decide (mos.community.sales_assistant): a person
   answers, the answer waits as a draft, or a ``whatsapp.reply`` is asked of the Action
   Gateway in the agent's name, which the ``Reply`` workflow then sends. An answer the
   output checks refused goes to a person. The instance ends ``completed``, or
   ``cancelled`` with the reason when the assistant could not run.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import SalesAnswer
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.community import sales_assistant
from mos.community.assistant_models import OPEN_ANSWERS, SalesAssistantAnswer
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import SalesAssistantRequest, SalesAssistantStep
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "sales_assistant"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "answer"
NO_AGENT: Final = (
    "The sales assistant has no active version: it needs a passing evaluation before it can answer."
)
NO_ANSWER: Final = "The sales assistant gave no usable answer."
NO_INPUT: Final = "The message does not fit the sales assistant's input."


def _done(row: SalesAssistantAnswer) -> SalesAssistantStep:
    return SalesAssistantStep(next="done", status=row.status, reason=row.reason)


async def _end(
    session: AsyncSession, ctx: OrgContext, row: SalesAssistantAnswer
) -> SalesAssistantStep:
    if row.workflow_instance_id is not None:
        instance = await session.get(
            WorkflowInstance, row.workflow_instance_id, with_for_update=True
        )
        if instance is not None and instance.state == "in_progress":
            if row.status in ("failed", "skipped"):
                why = workflow.Evidence(reason=(row.reason or row.status)[:500])
                await workflow.transition(session, ctx, instance, "cancelled", why)
            else:
                await workflow.transition(session, ctx, instance, "qa_review")
    return _done(row)


async def _fail(
    session: AsyncSession, ctx: OrgContext, row: SalesAssistantAnswer, reason: str
) -> SalesAssistantStep:
    row = await sales_assistant.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: SalesAssistantRequest, run_ref: str
) -> SalesAssistantStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await sales_assistant.get(session, request.answer_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_ANSWERS:
            return SalesAssistantStep(next="answer", task_id=task.id, status=row.status)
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
        trigger_ref=f"sales_assistant_answer:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await sales_assistant.start(session, ctx, row.id, instance.id, datetime.now(UTC))
    if row.status != "answering":
        return await _end(session, ctx, row)
    definition = sales_assistant.active_agent()
    if definition is None:
        return await _fail(session, ctx, row, NO_AGENT)
    try:
        payload = await sales_assistant.agent_input(session, row)
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except (InputContractError, ValueError):
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return SalesAssistantStep(next="answer", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: SalesAssistantRequest, task_id: UUID
) -> SalesAssistantStep:
    """Keeps the agent's answer and what code decided about it, or fails with the reason."""
    row = await sales_assistant.get(session, request.answer_id)
    if row.status not in OPEN_ANSWERS:
        return _done(row)
    task = await session.get(Task, task_id)
    if task is None:
        raise not_found("task")
    execution = await session.scalar(
        select(AgentExecution)
        .where(
            AgentExecution.task_id == task.id,
            (AgentExecution.status == "succeeded") | (AgentExecution.reason == "validation_failed"),
        )
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )
    if execution is None:
        why = task.state_reason or NO_ANSWER
        return await _fail(session, ctx, row, f"The sales assistant could not answer. {why}")
    agent = f"{execution.agent_id}@{execution.agent_version}"
    now = datetime.now(UTC)
    if execution.status == "succeeded":
        output = SalesAnswer.model_validate(execution.output)
        row = await sales_assistant.record_answer(
            session, ctx, row.id, execution.id, agent, output, now
        )
    else:
        issues = [
            str(i.get("code"))
            for i in execution.validation.get("issues", [])
            if i.get("severity") == "block"
        ]
        row = await sales_assistant.record_invalid(
            session, ctx, row.id, execution.id, agent, issues, now
        )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: SalesAssistantRequest, reason: str
) -> SalesAssistantStep:
    """The workflow itself failed: the message waits in the inbox as any other."""
    row = await sales_assistant.get(session, request.answer_id)
    if row.status not in OPEN_ANSWERS:
        return _done(row)
    return await _fail(session, ctx, row, reason)
