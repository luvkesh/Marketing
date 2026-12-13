"""The task graph scheduler (backlog 2.2.3) and its spend guard (2.2.5).

``TaskGraph`` drives one workflow instance's agent tasks in dependency order. Each round,
``step`` reads the graph in one transaction:

- An agent task that has not started runs once every task it depends on has been approved
  (or moved past approval): downstream work builds on reviewed output.
- When a dependency failed, was rejected or was cancelled, its dependents are cancelled
  with the reason, so they never wait for work that will not come.
- When the instance's agent spend passes the limit, every agent task that has not started
  and the instance itself are blocked with the reason: a runaway graph stops and a person
  decides what happens next.

Tasks without an agent are people's work; the graph does not run them, and a run ends
when nothing more can run without people. A graph claims its workflow instance (the
instance's ``temporal_workflow_id``) the first time it reads it, so events about the
instance name the graph and the relay can wake it again (after a review, on resume); an
instance another workflow drives is left alone.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.models import AgentExecution
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.workflow import service as workflow
from mos.workflow import state_machine as sm
from mos.workflow.models import Task, TaskDependency, WorkflowInstance

# Approved, or moved on from approval.
SATISFIED: Final = frozenset(sm.MAIN_PATH[sm.MAIN_PATH.index("approved") :])
ENDED_BADLY: Final = frozenset({"failed", "rejected", "cancelled"})
NOT_STARTED: Final = ("draft", "planned", "assigned")
# Per run of a graph, in billionths of a US dollar (ADR-018). A placeholder until budgets
# are decided (OD-03); the caller can set its own.
DEFAULT_SPEND_LIMIT_NANOS: Final = 2_000_000_000
SPEND_CURRENCY: Final = "USD"
SPEND_LIMIT: Final = "spend_limit"
DRIVEN_ELSEWHERE: Final = "driven_elsewhere"
# Events that can let more of a claimed graph run: a task reviewed and approved (or moved
# on), a task that ended badly (its dependents are cancelled), a new task, a resumed run.
WAKES_ON_TASK: Final = SATISFIED | ENDED_BADLY


def graph_id(instance_id: UUID) -> str:
    """The id of the ``TaskGraph`` run that drives an instance (GraphRequest.workflow_id)."""
    return f"task-graph:{instance_id}"


@dataclass
class Step:
    """One round: the tasks to run now, how many wait for others, and why the graph
    stopped, if it did."""

    ready: list[UUID] = field(default_factory=list)
    waiting: int = 0
    cancelled: list[UUID] = field(default_factory=list)
    spend_nanos: int = 0
    halted: str | None = None


async def spent(session: AsyncSession, instance_id: UUID) -> dict[str, int]:
    """Agent spend on the instance's tasks, per currency."""
    rows = await session.execute(
        select(AgentExecution.currency, func.sum(AgentExecution.cost_nanos))
        .join(Task, Task.id == AgentExecution.task_id)
        .where(Task.workflow_instance_id == instance_id)
        .group_by(AgentExecution.currency)
    )
    return {currency: int(total or 0) for currency, total in rows.all()}


async def step(
    session: AsyncSession,
    ctx: OrgContext,
    instance_id: UUID,
    *,
    spend_limit_nanos: int = DEFAULT_SPEND_LIMIT_NANOS,
    claim: bool = False,
) -> Step:
    """``claim``: this round runs in the instance's ``TaskGraph``, which drives it from now
    on (tests and callers that only read the graph leave it unset)."""
    instance = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.id == instance_id).with_for_update()
    )
    if instance is None:
        raise not_found("workflow")
    if claim:
        driver = graph_id(instance_id)
        if instance.temporal_workflow_id not in (None, driver):
            return Step(halted=DRIVEN_ELSEWHERE)
        if instance.temporal_workflow_id is None:
            instance.temporal_workflow_id = driver
            await audit.record(
                session,
                ctx,
                "workflow.driver_claimed",
                "workflow_instance",
                instance.id,
                {"driver": driver},
            )
    if instance.state in sm.TERMINAL or instance.state in sm.HOLDS:
        return Step(halted=f"workflow_{instance.state}")
    tasks = list(
        await session.scalars(
            select(Task)
            .where(Task.workflow_instance_id == instance_id)
            .order_by(Task.depth, Task.created_at, Task.id)
        )
    )
    pending = [t for t in tasks if t.agent_key is not None and t.state in NOT_STARTED]

    spend = await spent(session, instance_id)
    total = spend.get(SPEND_CURRENCY, 0)
    other = sorted(set(spend) - {SPEND_CURRENCY})
    if total > spend_limit_nanos or other:
        why = (
            f"agent spend in {', '.join(other)} cannot be checked against the limit"
            if other
            else f"agent spend {total} nanos {SPEND_CURRENCY} passed the limit of "
            f"{spend_limit_nanos}; a person decides what happens next"
        )
        for task in pending:
            await workflow.transition(session, ctx, task, "blocked", workflow.Evidence(reason=why))
        await workflow.transition(session, ctx, instance, "blocked", workflow.Evidence(reason=why))
        return Step(spend_nanos=total, halted=SPEND_LIMIT)

    by_id = {t.id: t for t in tasks}
    needs: dict[UUID, list[UUID]] = defaultdict(list)
    for dep in await session.scalars(
        select(TaskDependency).where(TaskDependency.task_id.in_([t.id for t in pending]))
    ):
        needs[dep.task_id].append(dep.depends_on_task_id)

    result = Step(spend_nanos=total)
    # Shallow first, so a cancellation reaches the whole chain below it in one round.
    for task in pending:
        upstream = [by_id[d] for d in needs[task.id]]
        ended = next((u for u in upstream if u.state in ENDED_BADLY), None)
        if ended is not None:
            reason = f"depends on {ended.key}, which was {ended.state}"
            await workflow.transition(
                session, ctx, task, "cancelled", workflow.Evidence(reason=reason)
            )
            result.cancelled.append(task.id)
        elif all(u.state in SATISFIED for u in upstream):
            for target in NOT_STARTED[NOT_STARTED.index(task.state) + 1 :]:
                await workflow.transition(session, ctx, task, target)
            result.ready.append(task.id)
        else:
            result.waiting += 1
    return result
