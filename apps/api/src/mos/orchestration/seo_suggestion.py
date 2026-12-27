"""The SEO suggestion workflow's steps (backlog 6.3.4; ``SeoSuggestion`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it analysing and adds
   the SEO strategist's task with the input kept when the person asked. Without an active
   agent version (it needs a passing evaluation first) the request fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tools.
3. ``record`` keeps the agent's proposals (mos.website.seo), each waiting for a person to
   accept it into a site change draft. The instance ends in ``qa_review``, or ``cancelled``
   with the reason when the request failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import SeoProposals
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import SeoSuggestionRequest, SeoSuggestionStep
from mos.website import seo
from mos.website.models import OPEN_SEO, SeoSuggestion
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "seo_suggestion"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "propose"
NO_AGENT: Final = (
    "The SEO strategist has no active version yet: it needs a passing evaluation before it "
    "can propose changes."
)
NO_ANSWER: Final = "The SEO strategist gave no usable answer."
NO_INPUT: Final = "The pages do not fit the SEO strategist's input."


def _done(row: SeoSuggestion) -> SeoSuggestionStep:
    return SeoSuggestionStep(next="done", status=row.status, reason=row.reason)


async def _suggestion(session: AsyncSession, suggestion_id: UUID) -> SeoSuggestion:
    row = await session.get(SeoSuggestion, suggestion_id)
    if row is None:
        raise not_found("suggestion")
    return row


async def _end(session: AsyncSession, ctx: OrgContext, row: SeoSuggestion) -> SeoSuggestionStep:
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
    session: AsyncSession, ctx: OrgContext, row: SeoSuggestion, reason: str
) -> SeoSuggestionStep:
    row = await seo.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: SeoSuggestionRequest, run_ref: str
) -> SeoSuggestionStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _suggestion(session, request.suggestion_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_SEO:
            return SeoSuggestionStep(next="propose", task_id=task.id, status=row.status)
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
        trigger_ref=f"seo_suggestion:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await seo.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(seo.AGENT)
    except ValueError:
        return await _fail(session, ctx, row, NO_AGENT)
    try:
        task = await agent_tasks.add_agent_task(
            session,
            ctx,
            instance,
            key=TASK_KEY,
            agent_key=definition.ref,
            payload=seo.agent_input(row),
        )
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return SeoSuggestionStep(next="propose", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: SeoSuggestionRequest, task_id: UUID
) -> SeoSuggestionStep:
    """Keeps the agent's proposals, or fails the request with the reason it has none."""
    row = await _suggestion(session, request.suggestion_id)
    if row.status not in OPEN_SEO:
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
        return await _fail(session, ctx, row, f"The SEO strategist could not answer. {why}")
    output = SeoProposals.model_validate(execution.output)
    row = await seo.record_answer(session, ctx, row.id, execution.id, output, datetime.now(UTC))
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: SeoSuggestionRequest, reason: str
) -> SeoSuggestionStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _suggestion(session, request.suggestion_id)
    if row.status not in OPEN_SEO:
        return _done(row)
    return await _fail(session, ctx, row, reason)
