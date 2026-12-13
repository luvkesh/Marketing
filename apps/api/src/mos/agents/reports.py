"""What agents' executions cost and how they ended, per workflow task, for the workflow
runs view (backlog 2.2.6)."""

from collections.abc import Sequence
from dataclasses import dataclass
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
