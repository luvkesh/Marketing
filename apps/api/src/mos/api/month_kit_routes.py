"""A month planned in one go, "Plan my month" (backlog 3.4.4): ask for a month around one
goal, read how the ideas, strategy and calendar steps went with what each drafted, and
approve or reject it all once. Reading needs ``knowledge.read``; asking and deciding need
``planning.write``; approving a kit that drafted a strategy also needs ``strategy.approve``."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.monthly_plan_routes import PlannedItemOut
from mos.api.strategy_routes import PillarOut
from mos.core.db import tenant_session
from mos.creative import auto_posts
from mos.planning import month_kits as svc

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["calendar"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
KitStatus = Literal["requested", "working", "ready", "applied", "rejected", "failed"]
StepStatus = Literal["waiting", "running", "done", "skipped", "failed"]


class MonthKitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: date = Field(description="Any day of the month to plan; this month or later.")
    objective_id: UUID = Field(description="The active goal the month leads with.")
    entries_wanted: int = Field(default=12, ge=1, le=60)


class KitStepOut(BaseModel):
    status: StepStatus
    note: str | None = Field(description="How the step went or why it did not run.")


class KitStepsOut(BaseModel):
    ideas: KitStepOut
    strategy: KitStepOut
    calendar: KitStepOut


class KitIdeaOut(BaseModel):
    index: int
    topic: str
    description: str
    status: Literal["pending", "accepted", "rejected"]
    included: bool = Field(description="Approving the month plan accepts this idea.")
    issues: list[str]
    warnings: list[str]
    opportunity_id: UUID | None


class KitIdeasOut(BaseModel):
    suggestion_id: UUID
    status: Literal["requested", "analysing", "answered", "failed"]
    summary: str | None
    ideas: list[KitIdeaOut]


class KitStrategyOut(BaseModel):
    id: UUID
    version: int
    status: Literal["draft", "in_review", "approved", "superseded"]
    title: str
    summary: str
    period_start: date
    period_end: date
    pillars: list[PillarOut]


class KitPlanOut(BaseModel):
    id: UUID
    status: Literal[
        "requested", "drafting", "escalated", "proposed", "applied", "rejected", "refused", "failed"
    ]
    summary: str | None
    reason: str | None
    items: list[PlannedItemOut]


class KitOutcomeOut(BaseModel):
    ideas_accepted: int
    strategy_approved: bool
    entries_created: int


class MonthKitOut(BaseModel):
    id: UUID
    month: date
    objective_id: UUID
    objective_name: str | None
    entries_wanted: int
    status: KitStatus
    steps: KitStepsOut
    ideas: KitIdeasOut | None
    strategy: KitStrategyOut | None
    plan: KitPlanOut | None
    pillar_names: dict[str, str] = Field(
        default_factory=dict,
        description="Theme key to name: the kit's own strategy and the approved strategies "
        "over the month.",
    )
    needs_strategy_approval: bool = Field(
        description="Approving also approves a strategy, so it needs strategy.approve."
    )
    reason: str | None = Field(description="Why the month plan failed.")
    requested_by: UUID
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None
    outcome: KitOutcomeOut | None = Field(description="What the decision did.")
    posts_started: int | None = Field(
        default=None,
        description="Set by approving: how many of its posts the AI team started writing "
        "ahead, as the person who asked for the month (they then wait in the month review).",
    )
    data_realm: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, v: svc.View) -> "MonthKitOut":
        kit = v.kit
        included = {i for i, _ in svc.pending_ideas(v.suggestion)}
        ideas = None
        if v.suggestion is not None:
            ideas = KitIdeasOut(
                suggestion_id=v.suggestion.id,
                status=v.suggestion.status,
                summary=v.suggestion.summary,
                ideas=[
                    KitIdeaOut(
                        index=i,
                        topic=c["topic"],
                        description=c["description"],
                        status=c["status"],
                        included=i in included,
                        issues=c.get("issues", []),
                        warnings=c.get("warnings", []),
                        opportunity_id=c.get("opportunity_id"),
                    )
                    for i, c in enumerate(v.suggestion.candidates)
                ],
            )
        strategy = None
        if v.strategy is not None:
            strategy = KitStrategyOut(
                id=v.strategy.id,
                version=v.strategy.version,
                status=v.strategy.status,
                title=v.strategy.title,
                summary=v.strategy.summary,
                period_start=v.strategy.period_start,
                period_end=v.strategy.period_end,
                pillars=[PillarOut(**p) for p in v.strategy.pillars],
            )
        plan = None
        if v.plan is not None:
            plan = KitPlanOut(
                id=v.plan.id,
                status=v.plan.status,
                summary=v.plan.summary,
                reason=v.plan.reason,
                items=[PlannedItemOut.model_validate(i) for i in v.plan.items],
            )
        return cls(
            id=kit.id,
            month=kit.month,
            objective_id=kit.objective_id,
            objective_name=None if v.objective is None else v.objective.name,
            entries_wanted=kit.entries_wanted,
            status=kit.status,
            steps=KitStepsOut.model_validate(v.steps or kit.steps),
            ideas=ideas,
            strategy=strategy,
            plan=plan,
            pillar_names=v.pillar_names,
            needs_strategy_approval=(
                kit.status == "ready"
                and v.strategy is not None
                and v.strategy.status == "in_review"
            ),
            reason=kit.reason,
            requested_by=kit.requested_by,
            decided_by=kit.decided_by,
            decided_at=kit.decided_at,
            note=kit.note,
            outcome=None if kit.outcome is None else KitOutcomeOut(**kit.outcome),
            data_realm=kit.data_realm,
            created_at=kit.created_at,
            updated_at=kit.updated_at,
        )


class MonthKitDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)


@router.post("/month-kits", response_model=MonthKitOut, status_code=202)
async def request_kit(body: MonthKitIn, s: Write, maker: Maker) -> MonthKitOut:
    """Plan a month around one goal. The ideas, a strategy and the calendar are drafted in
    the background; nothing is used until the month plan is approved. 409 ``kit_in_progress``
    while one for the month is being drafted or waits for approval, 409 ``plan_in_progress``
    while a monthly plan for the month is being drafted."""
    async with tenant_session(s.ctx, maker) as session:
        kit = await svc.request(
            session,
            s.ctx,
            s.brand_id,
            month=body.month,
            objective_id=body.objective_id,
            entries_wanted=body.entries_wanted,
        )
        return MonthKitOut.of(await svc.view(session, kit))


@router.get("/month-kits", response_model=list[MonthKitOut])
async def list_kits(s: Read, maker: Maker, month: date | None = None) -> list[MonthKitOut]:
    """The brand's one-click month plans, newest first (the latest 30)."""
    async with tenant_session(s.ctx, maker) as session:
        return [MonthKitOut.of(v) for v in await svc.listed(session, s.brand_id, month=month)]


@router.get("/month-kits/{kit_id}", response_model=MonthKitOut)
async def get_kit(kit_id: UUID, s: Read, maker: Maker) -> MonthKitOut:
    async with tenant_session(s.ctx, maker) as session:
        kit = await svc.get(session, s.brand_id, kit_id)
        return MonthKitOut.of(await svc.view(session, kit))


@router.post("/month-kits/{kit_id}/approve", response_model=MonthKitOut)
async def approve_kit(
    kit_id: UUID, s: Write, maker: Maker, body: MonthKitDecisionIn | None = None
) -> MonthKitOut:
    """One approval in your name: the ideas become accepted ideas, the strategy is approved
    and the plan's valid entries go on the calendar, each checked again. Only for a month
    plan that is ready."""
    async with tenant_session(s.ctx, maker) as session:
        kit = await svc.approve(
            session, s.ctx, s.brand_id, kit_id, note=body.note if body else None
        )
        view = await svc.view(session, kit)
        # Its posts are written ahead at once, as the person who asked for the month, so
        # the month review has them all to approve in one click (mos.creative.ahead).
        entries = [] if view.plan is None else _entry_ids(view.plan.items)
        started = await auto_posts.start_ahead(
            session, kit.organization_id, kit.requested_by, s.brand_id, entries
        )
        return MonthKitOut.of(view).model_copy(update={"posts_started": started})


def _entry_ids(items: list[dict[str, Any]]) -> list[UUID]:
    return [UUID(str(i["entry_id"])) for i in items if i.get("entry_id")]


@router.post("/month-kits/{kit_id}/reject", response_model=MonthKitOut)
async def reject_kit(
    kit_id: UUID, s: Write, maker: Maker, body: MonthKitDecisionIn | None = None
) -> MonthKitOut:
    """Turn the whole month plan down: nothing reaches the calendar, the ideas are rejected
    and the strategy goes back to a draft."""
    async with tenant_session(s.ctx, maker) as session:
        kit = await svc.reject(session, s.ctx, s.brand_id, kit_id, note=body.note if body else None)
        return MonthKitOut.of(await svc.view(session, kit))
