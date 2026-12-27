"""The research question workflow's steps (backlog 3.1.5; ``ResearchQuestion`` in
workflows.py).

1. ``prepare`` opens a ``workflow_instance`` for the asked question, marks it researching
   and adds the research agent's task with the question and its sources. Without an active
   agent version (it needs a passing evaluation first) the question fails at once, saying so.
2. The agent runs as an ``AgentTask`` workflow, with its read tools. A keyword question
   (backlog 3.1.6) runs the keyword analyst on the queries of its query report instead.
3. ``record`` keeps the agent's answer on the question: its findings wait there for people
   to accept or reject one by one (mos.research.questions). The instance ends in
   ``qa_review``, or ``cancelled`` with the reason when the question failed.

Every step is idempotent: Temporal may run an activity again after it committed.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import KeywordClusters, ResearchFindings
from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.orchestration import agent_tasks
from mos.orchestration.types import ResearchQuestionRunRequest, ResearchQuestionStep
from mos.research import questions
from mos.research.models import OPEN_QUESTION, ResearchQuestion
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "research_question"
DEFINITION_VERSION: Final = 1
TASK_KEY: Final = "research"
NO_RESEARCHER: Final = (
    "The research agent has no active version yet: it needs a passing evaluation before it "
    "can research."
)
NO_KEYWORD_ANALYST: Final = (
    "The keyword analyst has no active version yet: it needs a passing evaluation before it "
    "can analyse search queries."
)
NO_ANSWER: Final = "The research agent gave no usable answer."
NO_INPUT: Final = "The question and its sources do not fit the research agent's input."
# Who answers, in words, by agent.
NAMES: Final = {questions.RESEARCHER: "research agent", questions.KEYWORDS: "keyword analyst"}


def _done(row: ResearchQuestion) -> ResearchQuestionStep:
    return ResearchQuestionStep(next="done", status=row.status, reason=row.reason)


async def _question(session: AsyncSession, question_id: UUID) -> ResearchQuestion:
    row = await session.get(ResearchQuestion, question_id)
    if row is None:
        raise not_found("question")
    return row


async def _end(
    session: AsyncSession, ctx: OrgContext, row: ResearchQuestion
) -> ResearchQuestionStep:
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
    session: AsyncSession, ctx: OrgContext, row: ResearchQuestion, reason: str
) -> ResearchQuestionStep:
    row = await questions.mark_failed(session, ctx, row.id, reason, datetime.now(UTC))
    return await _end(session, ctx, row)


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: ResearchQuestionRunRequest, run_ref: str
) -> ResearchQuestionStep:
    """``run_ref`` names the Temporal run; preparing the same run again finds its task."""
    row = await _question(session, request.question_id)
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == existing.id, Task.key == TASK_KEY)
        )
        if task is not None and row.status in OPEN_QUESTION:
            return ResearchQuestionStep(next="research", task_id=task.id, status=row.status)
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
        trigger_ref=f"research_question:{row.id}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)
    row = await questions.start(session, ctx, row.id, instance.id)
    keywords = row.agent_key == questions.KEYWORDS
    try:
        definition = agent_tasks.definition_for(row.agent_key)
    except ValueError:
        return await _fail(session, ctx, row, NO_KEYWORD_ANALYST if keywords else NO_RESEARCHER)
    try:
        payload: BaseModel = (
            await questions.keyword_input(session, row)
            if keywords
            else await questions.researcher_input(session, row)
        )
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key=TASK_KEY, agent_key=definition.ref, payload=payload
        )
    except ProblemError as problem:
        return await _fail(session, ctx, row, problem.title)
    except InputContractError:
        why = NO_INPUT.replace("research agent", NAMES[row.agent_key])
        return await _fail(session, ctx, row, why)
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return ResearchQuestionStep(next="research", task_id=task.id, status=row.status)


async def record(
    session: AsyncSession, ctx: OrgContext, request: ResearchQuestionRunRequest, task_id: UUID
) -> ResearchQuestionStep:
    """Keeps the agent's answer, or fails the question with the reason it has none."""
    row = await _question(session, request.question_id)
    if row.status not in OPEN_QUESTION:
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
        why = task.state_reason or NO_ANSWER.replace("research agent", NAMES[row.agent_key])
        who = NAMES[row.agent_key]
        return await _fail(session, ctx, row, f"The {who} could not answer. {why}")
    output: ResearchFindings | KeywordClusters = (
        KeywordClusters.model_validate(execution.output)
        if row.agent_key == questions.KEYWORDS
        else ResearchFindings.model_validate(execution.output)
    )
    row = await questions.record_answer(
        session, ctx, row.id, execution.id, output, datetime.now(UTC)
    )
    return await _end(session, ctx, row)


async def fail(
    session: AsyncSession, ctx: OrgContext, request: ResearchQuestionRunRequest, reason: str
) -> ResearchQuestionStep:
    """The workflow itself failed: the question stops, so a person can ask again."""
    row = await _question(session, request.question_id)
    if row.status not in OPEN_QUESTION:
        return _done(row)
    return await _fail(session, ctx, row, reason)
