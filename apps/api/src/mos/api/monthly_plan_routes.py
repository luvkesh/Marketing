"""Monthly plans (backlog 3.4.3): ask the CMO monthly planner for a month of calendar entries,
read what it drafted with each item's issues, and approve or reject a plan that waits for a
person. Reading needs ``knowledge.read``; asking and deciding need ``planning.write``."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.calendar_routes import GatewayReasonOut
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.planning import monthly as svc

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["calendar"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
PlanStatus = Literal[
    "requested", "drafting", "escalated", "proposed", "applied", "rejected", "refused", "failed"
]


class MonthlyPlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: date = Field(description="Any day of the month to plan; this month or later.")
    entries_wanted: int = Field(default=20, ge=1, le=60)
    constraints: list[Annotated[str, Field(min_length=3, max_length=300)]] = Field(
        default_factory=list,
        max_length=svc.MAX_CONSTRAINTS,
        description="What the plan must respect, in plain words.",
    )


class PlanIssueOut(BaseModel):
    code: str
    message: str


class PlannedItemOut(BaseModel):
    key: str
    topic: str
    brief: str
    objective_id: UUID
    kpi_key: str
    channel: str
    format: str
    day: date
    time: str = Field(description="Wall-clock time in the brand's time zone, HH:MM.")
    campaign_id: UUID | None = None
    pillar_key: str | None = None
    opportunity_id: UUID | None = None
    rationale: str
    issues: list[PlanIssueOut] = Field(description="The calendar rules the item breaks.")
    entry_id: UUID | None = Field(default=None, description="The entry made from the item.")


class BrandIssueOut(BaseModel):
    severity: Literal["blocking", "major", "minor"]
    rule: str
    excerpt: str
    suggestion: str


class PlanReviewOut(BaseModel):
    verdict: Literal["pass", "revise", "reject"]
    issues: list[BrandIssueOut]


class MonthlyPlanOut(BaseModel):
    id: UUID
    month: date
    entries_wanted: int
    constraints: list[str]
    status: PlanStatus
    requested_by: UUID
    attempts: int = Field(description="How many drafts the planner made (at most two).")
    planner_execution_id: UUID | None
    summary: str | None
    items: list[PlannedItemOut]
    review: PlanReviewOut | None = Field(description="The Brand Guardian's review.")
    decision: Literal["allow", "needs_approval", "deny"] | None
    reasons: list[GatewayReasonOut] = Field(description="Why the gateway decided as it did.")
    autonomy_level: int | None
    reason: str | None = Field(description="Why the plan waits, failed, or was refused.")
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None
    data_realm: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, listed: svc.Listed) -> "MonthlyPlanOut":
        p, request = listed.plan, listed.request
        return cls(
            id=p.id,
            month=p.month,
            entries_wanted=p.entries_wanted,
            constraints=list(p.constraints),
            status=p.status,
            requested_by=p.requested_by,
            attempts=p.attempts,
            planner_execution_id=p.planner_execution_id,
            summary=p.summary,
            items=[PlannedItemOut.model_validate(i) for i in p.items],
            review=None if p.review is None else PlanReviewOut.model_validate(p.review),
            decision=None if request is None else request.decision,
            reasons=[] if request is None else [GatewayReasonOut(**r) for r in request.reasons],
            autonomy_level=None if request is None else request.autonomy_level,
            reason=p.reason,
            decided_by=p.decided_by,
            decided_at=p.decided_at,
            note=p.note,
            data_realm=p.data_realm,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )


class MonthlyPlanDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)


@router.post("/monthly-plans", response_model=MonthlyPlanOut, status_code=202)
async def request_plan(body: MonthlyPlanIn, s: Write, maker: Maker) -> MonthlyPlanOut:
    """Ask the planner for a month. The plan is drafted in the background; 409
    ``plan_in_progress`` while another plan for the month is being drafted."""
    async with tenant_session(s.ctx, maker) as session:
        plan = await svc.request_plan(
            session,
            s.ctx,
            s.brand_id,
            month=body.month,
            entries_wanted=body.entries_wanted,
            constraints=body.constraints,
        )
        return MonthlyPlanOut.of(await svc.one(session, s.brand_id, plan.id))


@router.get("/monthly-plans", response_model=list[MonthlyPlanOut])
async def list_plans(
    s: Read,
    maker: Maker,
    month: date | None = None,
    status: Annotated[list[PlanStatus] | None, Query()] = None,
) -> list[MonthlyPlanOut]:
    """The brand's monthly plans, newest first (the latest 50)."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.plans(session, s.brand_id, month=month, statuses=status or ())
        return [MonthlyPlanOut.of(r) for r in rows]


@router.get("/monthly-plans/{plan_id}", response_model=MonthlyPlanOut)
async def get_plan(plan_id: UUID, s: Read, maker: Maker) -> MonthlyPlanOut:
    async with tenant_session(s.ctx, maker) as session:
        return MonthlyPlanOut.of(await svc.one(session, s.brand_id, plan_id))


@router.post("/monthly-plans/{plan_id}/approve", response_model=MonthlyPlanOut)
async def approve_plan(
    plan_id: UUID, s: Write, maker: Maker, body: MonthlyPlanDecisionIn | None = None
) -> MonthlyPlanOut:
    """Put the plan's valid items on the calendar in your name, each checked again. Only
    for a plan that waits for a person (proposed or escalated)."""
    async with tenant_session(s.ctx, maker) as session:
        note = body.note if body else None
        await svc.approve(session, s.ctx, s.brand_id, plan_id, note=note)
        return MonthlyPlanOut.of(await svc.one(session, s.brand_id, plan_id))


@router.post("/monthly-plans/{plan_id}/reject", response_model=MonthlyPlanOut)
async def reject_plan(
    plan_id: UUID, s: Write, maker: Maker, body: MonthlyPlanDecisionIn | None = None
) -> MonthlyPlanOut:
    async with tenant_session(s.ctx, maker) as session:
        note = body.note if body else None
        await svc.reject(session, s.ctx, s.brand_id, plan_id, note=note)
        return MonthlyPlanOut.of(await svc.one(session, s.brand_id, plan_id))
