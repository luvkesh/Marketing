"""What agents' executions cost and how they ended: per workflow task for the workflow runs
view (backlog 2.2.6), and per agent for the workforce pages (backlog 2.3.6)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.models import AgentExecution


@dataclass(frozen=True)
class TaskExecutions:
    executions: int
    # Exact nanos per currency (ADR-018).
    cost_nanos: dict[str, int]
    last_status: str | None
    last_reason: str | None


async def by_task(session: AsyncSession, task_ids: Sequence[UUID]) -> dict[UUID, TaskExecutions]:
    if not task_ids:
        return {}
    totals: dict[UUID, tuple[int, dict[str, int]]] = {}
    rows = await session.execute(
        select(
            AgentExecution.task_id,
            AgentExecution.currency,
            func.count(),
            func.sum(AgentExecution.cost_nanos),
        )
        .where(AgentExecution.task_id.in_(list(task_ids)))
        .group_by(AgentExecution.task_id, AgentExecution.currency)
    )
    for task_id, currency, n, cost in rows:
        assert task_id is not None  # noqa: S101 (filtered above)
        count, costs = totals.get(task_id, (0, {}))
        totals[task_id] = (count + n, {**costs, currency: int(cost)})
    latest = await session.execute(
        select(AgentExecution.task_id, AgentExecution.status, AgentExecution.reason)
        .where(AgentExecution.task_id.in_(list(totals)))
        .ext(distinct_on(AgentExecution.task_id))
        .order_by(
            AgentExecution.task_id, AgentExecution.created_at.desc(), AgentExecution.id.desc()
        )
    )
    last = {task_id: (status, reason) for task_id, status, reason in latest}
    return {
        task_id: TaskExecutions(count, costs, *last.get(task_id, (None, None)))
        for task_id, (count, costs) in totals.items()
    }


@dataclass
class AgentActivity:
    executions: int = 0
    # Executions per status (EXECUTION_STATUSES); a status with none is left out.
    by_status: dict[str, int] = field(default_factory=dict)
    # Exact nanos per currency (ADR-018).
    cost_nanos: dict[str, int] = field(default_factory=dict)
    last_run_at: datetime | None = None


async def by_agent(
    session: AsyncSession, brand_id: UUID, since: datetime, agent_id: str | None = None
) -> dict[str, AgentActivity]:
    """Each agent's executions for a brand since a time: how many, how they ended, what they
    cost and when the last one ran. Agents without executions are left out."""
    query = (
        select(
            AgentExecution.agent_id,
            AgentExecution.status,
            AgentExecution.currency,
            func.count(),
            func.sum(AgentExecution.cost_nanos),
            func.max(AgentExecution.created_at),
        )
        .where(AgentExecution.brand_id == brand_id, AgentExecution.created_at >= since)
        .group_by(AgentExecution.agent_id, AgentExecution.status, AgentExecution.currency)
    )
    if agent_id is not None:
        query = query.where(AgentExecution.agent_id == agent_id)
    found: dict[str, AgentActivity] = {}
    for agent, status, currency, n, cost, last in await session.execute(query):
        activity = found.setdefault(agent, AgentActivity())
        activity.executions += n
        activity.by_status[status] = activity.by_status.get(status, 0) + n
        activity.cost_nanos[currency] = activity.cost_nanos.get(currency, 0) + int(cost)
        if activity.last_run_at is None or last > activity.last_run_at:
            activity.last_run_at = last
    return found


async def recent(
    session: AsyncSession,
    brand_id: UUID,
    agent_id: str,
    limit: int,
    status: str | None = None,
) -> list[AgentExecution]:
    """An agent's latest executions for a brand, newest first."""
    query = (
        select(AgentExecution)
        .where(AgentExecution.brand_id == brand_id, AgentExecution.agent_id == agent_id)
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(limit)
    )
    if status is not None:
        query = query.where(AgentExecution.status == status)
    return list(await session.scalars(query))


async def execution(
    session: AsyncSession, brand_id: UUID, execution_id: UUID
) -> AgentExecution | None:
    """One execution of a brand; None for another brand's (or none)."""
    return await session.scalar(
        select(AgentExecution).where(
            AgentExecution.id == execution_id, AgentExecution.brand_id == brand_id
        )
    )


def generations(found: AgentExecution) -> list[UUID]:
    """The model generations an execution made: one per step of a tool loop."""
    ids = list(found.generation_ids)
    if found.generation_id is not None and found.generation_id not in ids:
        ids.insert(0, found.generation_id)
    return ids
