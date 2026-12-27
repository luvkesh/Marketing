"""A person's own alerts (growth backlog G.7.2). Any member reads and marks their own;
nobody sees another person's, owners included."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.alerts import service
from mos.alerts.models import Alert
from mos.api.deps import Maker, require
from mos.core.db import OrgContext, tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["alerts"])
Member = Annotated[OrgContext, Depends(require("org.read"))]
Kind = Literal[
    "approval_waiting", "budget_limit", "competitor_change", "complaint_review", "summary"
]


class AlertOut(BaseModel):
    id: UUID
    brand_id: UUID | None
    kind: Kind
    title: str
    body: str
    link_path: str
    created_at: datetime
    read_at: datetime | None


class AlertsOut(BaseModel):
    unread: int
    total: int = Field(description="How many alerts the list pages through (same filter).")
    alerts: list[AlertOut]


class ReadAllOut(BaseModel):
    read: int


def alert_out(row: Alert) -> AlertOut:
    return AlertOut.model_validate(row, from_attributes=True)


@router.get("/alerts", response_model=AlertsOut)
async def my_alerts(
    ctx: Member,
    maker: Maker,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Any:
    """Your alerts in this organization, newest first, one page at a time, with how many
    there are and how many are unread."""
    async with tenant_session(ctx, maker) as session:
        rows = await service.mine(session, ctx, unread_only=unread_only, limit=limit, offset=offset)
        return AlertsOut(
            unread=await service.unread_count(session, ctx),
            total=await service.mine_count(session, ctx, unread_only=unread_only),
            alerts=[alert_out(r) for r in rows],
        )


@router.post("/alerts/{alert_id}/read", response_model=AlertOut)
async def read_alert(ctx: Member, maker: Maker, alert_id: UUID) -> Any:
    async with tenant_session(ctx, maker) as session:
        return alert_out(await service.mark_read(session, ctx, alert_id))


@router.post("/alerts/read-all", response_model=ReadAllOut)
async def read_all(ctx: Member, maker: Maker) -> Any:
    async with tenant_session(ctx, maker) as session:
        return ReadAllOut(read=await service.mark_all_read(session, ctx))
