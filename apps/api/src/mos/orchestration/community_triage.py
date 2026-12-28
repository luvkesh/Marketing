"""The community triage workflow's steps (backlog 5.6.1 part 2, 5.6.2 part 2;
``CommunityTriage`` in workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the request, marks it analysing and adds
   the community manager's task with the comments still untouched. Without an active agent
   version (it needs a passing evaluation first) the request fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tools.
3. ``record`` applies the agent's answer to the comments (mos.community.triage): categories,
   escalations and suggested replies, which people edit and send. The instance ends in
   ``qa_review``, or ``cancelled`` with the reason when the request failed.

For comments, each author Lead Hunter would offer a call to (``mos.leads.api.booking_link_for``)
comes with the brand's booking page: the agent may offer it, and First Hello lets a reply
hold exactly that link without a person. It is read again when the answer is kept, so a lead
that moved on in the meantime gets no link.

A request of kind ``reviews`` (First Hello on reviews) runs the same steps over reviews: its
input and answer are ``mos.reputation.first_hello``'s.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import CommunityTriage as TriageAnswer
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.community import triage
from mos.community.first_hello_models import FirstHelloAnswer
from mos.community.models import OPEN_TRIAGE, CommunityComment, CommunityTriage
from mos.core.config import get_settings
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.leads import api as leads
from mos.orchestration import agent_tasks
from mos.orchestration.types import CommunityTriageRequest, CommunityTriageStep
from mos.reputation import first_hello as review_hello
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "community_triage"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "sort"
NO_ANALYST: Final = (
    "The community manager has no active version yet: it needs a passing evaluation before "
    "it can sort comments."
)
NO_ANSWER: Final = "The community manager gave no usable answer."
NO_INPUT: Final = "The comments do not fit the community manager's input."


def _done(row: CommunityTriage) -> CommunityTriageStep:
    return CommunityTriageStep(next="done", status=row.status, reason=row.reason)


async def _triage(session: AsyncSession, triage_id: UUID) -> CommunityTriage:
    row = await session.get(CommunityTriage, triage_id)
    if row is None:
        raise not_found("triage")
    return row


async def _booking_links(session: AsyncSession, row: CommunityTriage) -> dict[UUID, str]:
    """The booking page each comment's author may be offered, for the comments that have
    one (none for reviews)."""
    if row.kind == review_hello.KIND or not row.comment_ids:
        return {}
    settings = get_settings()
    found: dict[UUID, str] = {}
    for comment in await session.scalars(
        select(CommunityComment).where(CommunityComment.id.in_(row.comment_ids))
    ):
        link = await leads.booking_link_for(
            session,
            row.brand_id,
            channel=comment.channel,
            author_ref=comment.author_ref,
            settings=settings,
        )
        if link is not None:
            found[comment.id] = link
    return found


async def _end(session: AsyncSession, ctx: OrgContext, row: CommunityTriage) -> CommunityTriageStep:
    """Leaves the instance for people to read the answer, or cancelled when there is none."""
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
    session: AsyncSession, ctx: OrgContext, row: CommunityTriage, reason: str
) -> CommunityTriageStep:
    row = await triage.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: CommunityTriageRequest, run_ref: str
) -> CommunityTriageStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _triage(session, request.triage_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_TRIAGE:
            return CommunityTriageStep(next="sort", task_id=task.id, status=row.status)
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
        trigger_ref=f"community_triage:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await triage.start(session, ctx, row.id, instance.id)
    try:
        definition = agent_tasks.definition_for(triage.AGENT)
    except ValueError:
        return await _fail(session, ctx, row, NO_ANALYST)
    try:
        payload = (
            await review_hello.agent_input(session, row)
            if row.kind == review_hello.KIND
            else await triage.agent_input(session, row, await _booking_links(session, row))
        )
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        return await _fail(session, ctx, row, NO_INPUT)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return CommunityTriageStep(next="sort", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: CommunityTriageRequest, task_id: UUID
) -> CommunityTriageStep:
    """Keeps the agent's answer, or fails the request with the reason it has none."""
    row = await _triage(session, request.triage_id)
    if row.status not in OPEN_TRIAGE:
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
        return await _fail(session, ctx, row, f"The community manager could not answer. {why}")
    output = TriageAnswer.model_validate(execution.output)
    agent = f"{execution.agent_id}@{execution.agent_version}"
    now = datetime.now(UTC)
    if row.kind == review_hello.KIND:
        row = await review_hello.record_answer(
            session, ctx, row.id, execution.id, agent, output, now
        )
    else:
        links = await _booking_links(session, row)
        row = await triage.record_answer(
            session, ctx, row.id, execution.id, agent, output, now, links
        )
        await _note_leads(session, ctx, row)
    return await _end(session, ctx, row)


# What a First Hello answer tells Lead Hunter: someone who asks something may want to buy.
# Lead Hunter's code still decides the lead's stage (mos.leads).
ASKED: Final = "Asked a question that First Hello read on {channel}."


async def _note_leads(session: AsyncSession, ctx: OrgContext, row: CommunityTriage) -> None:
    """Once First Hello has decided its replies, each comment the community manager called a
    question is noted to Lead Hunter as a buying signal. A note that cannot be kept is left
    out: it never stops the reply."""
    if not row.auto:
        return
    asked = await session.execute(
        select(FirstHelloAnswer.comment_id, CommunityComment.channel)
        .join(CommunityComment, CommunityComment.id == FirstHelloAnswer.comment_id)
        .where(FirstHelloAnswer.triage_id == row.id, FirstHelloAnswer.category == "question")
    )
    for comment_id, channel in asked:
        if comment_id is None:
            continue  # a review (it has no comment)
        try:
            async with session.begin_nested():
                await leads.note_signal(
                    session,
                    ctx,
                    row.brand_id,
                    comment_id=comment_id,
                    reason=ASKED.format(channel=channel.replace("_", " ").capitalize()),
                    now=datetime.now(UTC),
                )
        except ProblemError:
            continue


async def fail(
    session: AsyncSession, ctx: OrgContext, request: CommunityTriageRequest, reason: str
) -> CommunityTriageStep:
    """The workflow itself failed: the request stops, so a person can ask again."""
    row = await _triage(session, request.triage_id)
    if row.status not in OPEN_TRIAGE:
        return _done(row)
    return await _fail(session, ctx, row, reason)
