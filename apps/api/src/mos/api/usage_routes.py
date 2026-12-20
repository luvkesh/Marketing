"""Usage per organization and calendar month (backlog 9.2.1): ``usage_meter@1`` computed from
the ledgers, and the statements that freeze a closed month. Reading needs ``analytics.read``
and a member of every brand; closing a month is for owners (``budget.manage``)."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import Maker, require
from mos.billing import usage
from mos.billing.models import UsageStatement
from mos.core.db import OrgContext, tenant_session
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["usage"])
Read = Annotated[OrgContext, Depends(require("analytics.read"))]
Close = Annotated[OrgContext, Depends(require("budget.manage"))]
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"


class LedgerOut(BaseModel):
    rows: int = Field(description="Ledger rows the month's figures were computed from.")
    ids_sha256: str = Field(description="sha256 of those rows' ids, in order.")


class StatementOut(BaseModel):
    id: UUID
    month: str = Field(description="YYYY-MM, UTC.")
    meter: str
    figures: list[MetricValue]
    ledgers: dict[str, LedgerOut]
    inputs_sha256: str
    closed_by: UUID
    closed_at: datetime


class UsageOut(BaseModel):
    month: str
    meter: str = Field(description="The meter and its version, e.g. usage_meter@1.")
    period_start: datetime
    period_end: datetime = Field(description="Excluded.")
    open: Literal[True, False] = Field(
        description="True until the month has ended and settled; only then can it be closed."
    )
    billable_realm: Literal["live"] = Field(
        default="live",
        description="Figures with a data realm are given per realm; only live is billable.",
    )
    figures: list[MetricValue]
    ledgers: dict[str, LedgerOut]
    inputs_sha256: str
    statement: StatementOut | None
    matches_statement: bool | None = Field(
        description="The ledgers still give the closed statement (None: not closed)."
    )


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: str = Field(pattern=MONTH, description="YYYY-MM, a month that has ended.")


def _ledgers(raw: dict[str, Any]) -> dict[str, LedgerOut]:
    return {name: LedgerOut.model_validate(value) for name, value in raw.items()}


def _statement(row: UsageStatement) -> StatementOut:
    return StatementOut(
        id=row.id,
        month=row.month.strftime("%Y-%m"),
        meter=row.meter,
        figures=[MetricValue.model_validate(f) for f in row.figures],
        ledgers=_ledgers(row.ledgers),
        inputs_sha256=row.inputs_sha256,
        closed_by=row.closed_by,
        closed_at=row.closed_at,
    )


@router.get("/usage", response_model=UsageOut)
async def get_usage(
    ctx: Read,
    maker: Maker,
    month: Annotated[str | None, Query(pattern=MONTH, description="YYYY-MM; this month.")] = None,
) -> UsageOut:
    now = datetime.now(UTC)
    chosen = usage.Month.parse(month) if month else usage.Month.of(now)
    async with tenant_session(ctx, maker) as session:
        found = await usage.month_usage(session, ctx, chosen, now)
    return usage_out(chosen, found)


def usage_out(chosen: usage.Month, found: usage.MonthUsage) -> UsageOut:
    """Also the platform back office's answer for one organization's month."""
    u = found.usage
    return UsageOut(
        month=chosen.label,
        meter=usage.METER_REF,
        period_start=chosen.start,
        period_end=chosen.end,
        open=found.open,
        figures=u.figures,
        ledgers=_ledgers(u.ledgers_json()),
        inputs_sha256=u.inputs_sha256,
        statement=_statement(found.statement) if found.statement else None,
        matches_statement=found.matches_statement,
    )


@router.get("/usage/statements", response_model=list[StatementOut])
async def list_statements(ctx: Read, maker: Maker) -> list[StatementOut]:
    async with tenant_session(ctx, maker) as session:
        return [_statement(r) for r in await usage.statements(session, ctx)]


@router.post("/usage/statements", response_model=StatementOut, status_code=201)
async def close_month(body: CloseIn, ctx: Close, maker: Maker) -> StatementOut:
    async with tenant_session(ctx, maker) as session:
        row = await usage.close_month(
            session, ctx, usage.Month.parse(body.month), datetime.now(UTC)
        )
        return _statement(row)
