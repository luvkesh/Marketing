"""Model cost attribution (backlog 2.7.1, COST_MODEL.md §2): the ``model_usage`` ledger summed
by what each call's cost is attributed to.

Every ledger row counts once in every grouping, and rows without that attribution form
their own group (key ``None``), so the lines of any grouping add up to the ledger total for
the period. Sums are exact integers (nanos, ADR-018) per currency, never converted.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import SQLColumnExpression, String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import Label

from mos.model_gateway.models import ModelUsage

GroupBy = Literal[
    "department", "agent", "workflow", "task_type", "model", "brand", "requester", "day"
]
GROUPS: tuple[GroupBy, ...] = get_args(GroupBy)


def _key(group_by: GroupBy) -> SQLColumnExpression[Any]:
    match group_by:
        case "department":
            return ModelUsage.department
        case "agent":
            return ModelUsage.agent_ref
        case "workflow":
            return ModelUsage.workflow_key
        case "task_type":
            return ModelUsage.task_type
        case "model":
            return ModelUsage.provider + "/" + ModelUsage.model
        case "brand":
            return cast(ModelUsage.brand_id, String)
        case "requester":
            return ModelUsage.requested_by_type
        case "day":
            return cast(func.date(func.timezone("UTC", ModelUsage.created_at)), String)


@dataclass(frozen=True)
class CostLine:
    key: str | None
    currency: str
    cost_nanos: int
    # Ledger rows: one per provider attempt, so retries and fallbacks are counted.
    attempts: int
    # Gateway calls (an agent step, an eval case): attempts grouped by generation.
    generations: int
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class CostReport:
    group_by: GroupBy
    totals: list[CostLine]
    lines: list[CostLine]


async def report(
    session: AsyncSession,
    start: datetime,
    end: datetime,
    group_by: GroupBy,
    *,
    brand_ids: frozenset[UUID] | None = None,
) -> CostReport:
    """Costs of calls made in ``[start, end)``. ``brand_ids`` limits them to those brands
    (organization-wide calls, without a brand, are then left out)."""
    where = [ModelUsage.created_at >= start, ModelUsage.created_at < end]
    if brand_ids is not None:
        where.append(ModelUsage.brand_id.in_(brand_ids))
    measures = (
        func.coalesce(func.sum(ModelUsage.cost_nanos), 0),
        func.count(),
        func.count(func.distinct(ModelUsage.generation_id)),
        func.coalesce(func.sum(ModelUsage.input_tokens), 0),
        func.coalesce(func.sum(ModelUsage.output_tokens), 0),
    )
    key: Label[Any] = _key(group_by).label("key")
    rows = await session.execute(
        select(key, ModelUsage.currency, *measures)
        .where(*where)
        .group_by(key, ModelUsage.currency)
        .order_by(func.sum(ModelUsage.cost_nanos).desc(), key)
    )
    lines = [CostLine(r[0], r[1], int(r[2]), r[3], r[4], int(r[5]), int(r[6])) for r in rows]
    totals = await session.execute(
        select(ModelUsage.currency, *measures)
        .where(*where)
        .group_by(ModelUsage.currency)
        .order_by(ModelUsage.currency)
    )
    return CostReport(
        group_by,
        [CostLine(None, r[0], int(r[1]), r[2], r[3], int(r[4]), int(r[5])) for r in totals],
        lines,
    )
