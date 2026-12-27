"""The sufficiency gate (backlog 8.2.1, AUTONOMY_POLICY.md §5): the organization's
thresholds, and the gate checked for a change to one paid campaign. Decision scoring
(backlog 8.2.2): evaluate a paid campaign, and the decisions stored. Routine rules (backlog
8.4.1): a decision asked of the Action Gateway as the optimization engine."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope, require
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.governance.models import ActionRequest
from mos.measurement.values import MetricValue
from mos.optimization import actions, gates, scoring
from mos.optimization.models import BOUNDS, OptimizationDecision
from mos.tenancy import service as tenancy

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["optimization"])

Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Govern = Annotated[OrgContext, Depends(require("governance.manage"))]
Manage = Annotated[BrandScope, Depends(brand_scope("ads.manage"))]
# The same as gates.CHANGES (a test keeps them equal).
Change = Literal["budget_change", "pause", "resume", "creative_swap", "audience_change"]


class ThresholdValues(BaseModel):
    min_impressions: int = Field(description="Impressions each arm needs.")
    min_conversions: int = Field(description="Conversions each arm needs.")
    min_clicks: int = Field(description="Clicks each arm needs, for a traffic objective.")
    cooling_off_hours: int = Field(
        description="No change to the same thing within this many hours, unless a pause."
    )


class ThresholdsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_impressions: int = Field(ge=0, le=BOUNDS["min_impressions"][1])
    min_conversions: int = Field(ge=0, le=BOUNDS["min_conversions"][1])
    min_clicks: int = Field(ge=0, le=BOUNDS["min_clicks"][1])
    cooling_off_hours: int = Field(ge=0, le=BOUNDS["cooling_off_hours"][1])


class ThresholdsOut(BaseModel):
    thresholds: ThresholdValues = Field(description="What the gate uses for the organization.")
    platform_minimums: ThresholdValues = Field(description="Nothing may be set below these.")
    platform_maximums: ThresholdValues
    default: bool = Field(description="True: the organization uses the platform minimums.")
    updated_at: datetime | None
    updated_by: UUID | None


class RequirementOut(BaseModel):
    code: Literal["impressions", "conversions", "clicks", "learning_period", "cooling_off"]
    status: Literal["met", "short", "unavailable"] = Field(
        description="Unavailable: an input is missing (never counted as zero)."
    )
    have: int | None = Field(description="What there is; None when it is not known.")
    need: int | None
    unit: Literal["impressions", "conversions", "clicks", "hours"] | None
    more_needed: int | None = Field(description="How much more is needed, when short.")
    arm: str | None = Field(description="The arm a count is for (a campaign's platform id).")
    until: datetime | None = Field(description="When a learning period or cooling-off ends.")
    ref: str | None = Field(description="The earlier decision that started a cooling-off.")
    reason: str | None


class GateOut(BaseModel):
    status: Literal["passed", "insufficient_data"]
    passed: bool
    change: Change
    traffic: bool = Field(description="True: judged by clicks rather than conversions.")
    requirements: list[RequirementOut]
    missing: list[RequirementOut] = Field(description="The requirements not met.")
    thresholds: ThresholdValues
    method: str
    data_realm: str | None
    checked_at: datetime


def _thresholds_out(t: gates.Thresholds) -> ThresholdValues:
    return ThresholdValues.model_validate(t.as_json())


async def _read(ctx: OrgContext, maker: Maker) -> ThresholdsOut:
    async with tenant_session(ctx, maker) as session:
        values, row = await gates.thresholds(session)
        return ThresholdsOut(
            thresholds=_thresholds_out(values),
            platform_minimums=_thresholds_out(gates.PLATFORM_MINIMUMS),
            platform_maximums=_thresholds_out(gates.PLATFORM_MAXIMUMS),
            default=row is None,
            updated_at=None if row is None else row.updated_at,
            updated_by=None if row is None else row.updated_by,
        )


@router.get("/optimization/thresholds", response_model=ThresholdsOut)
async def get_optimization_thresholds(ctx: OrgRead, maker: Maker) -> ThresholdsOut:
    """The sufficiency thresholds every optimization step's gate uses."""
    return await _read(ctx, maker)


@router.put("/optimization/thresholds", response_model=ThresholdsOut)
async def set_optimization_thresholds(
    body: ThresholdsIn, ctx: Govern, maker: Maker
) -> ThresholdsOut:
    """Set the organization's thresholds. 422 ``below_platform_minimum`` or
    ``above_platform_maximum`` names the field and its bound; 403 ``people_only``. They
    gate every brand's optimizations: 403 ``all_brands_required`` for someone limited to
    some brands."""
    tenancy.whole_organization(ctx)
    async with tenant_session(ctx, maker) as session:
        await gates.set_thresholds(session, ctx, gates.Thresholds(**body.model_dump()))
    return await _read(ctx, maker)


@router.get(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/optimization-gate", response_model=GateOut
)
async def check_ad_campaign_gate(
    campaign_id: UUID,
    s: Read,
    maker: Maker,
    change: Annotated[Change, Query(description="The change being considered.")] = (
        "budget_change"
    ),
) -> GateOut:
    """Whether there is enough data for the change: passed, or ``insufficient_data`` with
    each requirement not met, what it has and what it needs."""
    async with tenant_session(s.ctx, maker) as session:
        r = await gates.check_campaign(session, s.brand_id, campaign_id, change)
        return GateOut(
            status=r.status,
            passed=r.passed,
            change=change,
            traffic=r.traffic,
            requirements=[RequirementOut.model_validate(q.as_json()) for q in r.requirements],
            missing=[RequirementOut.model_validate(q.as_json()) for q in r.missing],
            thresholds=_thresholds_out(r.thresholds),
            method=r.method,
            data_realm=r.data_realm,
            checked_at=r.checked_at,
        )


# Decision scoring (backlog 8.2.2).

CandidateName = Literal["keep", "scale_down", "scale_up", "pause", "swap"]


class KpiScoreOut(BaseModel):
    objective_id: str
    kpi_key: str
    status: Literal["scored", "unavailable", "not_applicable"] = Field(
        description="not_applicable: a rate when nothing would be delivered (a pause)."
    )
    expected: MetricValue = Field(
        description="Per day: calculated for keep (the campaign's own average), forecast "
        "for the others; money in minor units."
    )
    change: str | None = Field(description="Expected change from keeping it as it is.")
    relative_error: str | None = None
    z: str | None = Field(description="The change in standard errors, better positive.")
    reason: str | None


class FloorOut(BaseModel):
    objective_id: str
    kpi_key: str
    floor: str | None
    expected: str | None
    status: Literal["kept", "breached", "not_applicable", "not_checked"]
    reason: str | None


class CandidateOut(BaseModel):
    name: CandidateName
    status: Literal["scored", "excluded", "skipped"] = Field(
        description="excluded: past a floor; skipped: not possible (a swap without ad sets)."
    )
    score: str | None = Field(description="Weighted standard errors; keep is 0.")
    multiplier: str | None = None
    weight_covered: str | None = Field(
        default=None, description="The share of the objective weights it could be scored on."
    )
    spend_per_day_minor: int | None = None
    currency: str | None = None
    kpis: list[KpiScoreOut] = []
    floors: list[FloorOut] = []
    reason: str | None


class ReasonOut(BaseModel):
    code: str
    message: str


class OptimizationDecisionOut(BaseModel):
    id: UUID
    ad_campaign_id: UUID
    kind: Literal["insufficient_data", "hold", "change"]
    status: str
    candidates: list[CandidateOut]
    chosen: CandidateName | None
    challenger: CandidateName | None = Field(
        description="The candidate that beat keep by the margin this time."
    )
    streak: int = Field(description="Evaluations in a row the challenger has won.")
    rationale: str
    reasons: list[ReasonOut]
    data_refs: list[str]
    weights_version: int | None
    gate: GateOut
    method_versions: dict[str, Any]
    expected_outcome: dict[str, Any] | None
    observed_outcome: dict[str, Any] | None
    action_request_id: UUID | None
    data_realm: str
    evaluated_at: datetime
    evaluated_by: UUID | None


def _decision_out(d: OptimizationDecision) -> OptimizationDecisionOut:
    return OptimizationDecisionOut(
        id=d.id,
        ad_campaign_id=d.ad_campaign_id,
        kind=d.kind,
        status=d.status,
        candidates=[CandidateOut.model_validate(c) for c in d.candidates],
        chosen=d.chosen,
        challenger=d.challenger,
        streak=d.streak,
        rationale=d.rationale,
        reasons=[ReasonOut.model_validate(r) for r in d.reasons],
        data_refs=d.data_refs,
        weights_version=d.weights_version,
        gate=GateOut.model_validate(d.gate),
        method_versions=d.method_versions,
        expected_outcome=d.expected_outcome,
        observed_outcome=d.observed_outcome,
        action_request_id=d.action_request_id,
        data_realm=d.data_realm,
        evaluated_at=d.evaluated_at,
        evaluated_by=d.evaluated_by,
    )


@router.post(
    "/brands/{brand_id}/ad-campaigns/{campaign_id}/optimization-decisions",
    response_model=OptimizationDecisionOut,
    status_code=201,
)
async def evaluate_ad_campaign(
    campaign_id: UUID, s: Manage, maker: Maker, request: Request
) -> OptimizationDecisionOut:
    """Evaluate the campaign now and store the decision. It only proposes (nothing is
    asked of the gateway): ``insufficient_data`` when the gate fails, otherwise ``hold`` or
    ``change`` with the candidates' scores. 409 ``campaign_not_running``."""
    settings: Settings = request.app.state.settings
    async with tenant_session(s.ctx, maker) as session:
        d = await scoring.evaluate(
            session,
            s.ctx,
            s.brand_id,
            campaign_id,
            margin=settings.optimization_switch_margin,
        )
        return _decision_out(d)


@router.get(
    "/brands/{brand_id}/optimization-decisions", response_model=list[OptimizationDecisionOut]
)
async def list_optimization_decisions(
    s: Read,
    maker: Maker,
    ad_campaign_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[OptimizationDecisionOut]:
    """The brand's optimization decisions, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await scoring.list_decisions(session, s.brand_id, ad_campaign_id, limit)
        return [_decision_out(d) for d in rows]


@router.get(
    "/brands/{brand_id}/optimization-decisions/{decision_id}",
    response_model=OptimizationDecisionOut,
)
async def get_optimization_decision(
    decision_id: UUID, s: Read, maker: Maker
) -> OptimizationDecisionOut:
    async with tenant_session(s.ctx, maker) as session:
        return _decision_out(await scoring.get_decision(session, s.brand_id, decision_id))


class DecisionRequestedOut(BaseModel):
    decision: OptimizationDecisionOut
    ad_decision_id: UUID
    ad_decision_status: str = Field(
        description="requested (allowed or waiting for an approval) or rejected by the gateway."
    )
    gateway_decision: Literal["allow", "needs_approval", "deny"] | None


@router.post(
    "/brands/{brand_id}/optimization-decisions/{decision_id}/request",
    response_model=DecisionRequestedOut,
)
async def request_optimization_decision(
    decision_id: UUID, s: Manage, maker: Maker
) -> DecisionRequestedOut:
    """Ask the Action Gateway for the decision's pause or budget change as the optimization
    engine (an agent of paid media): the brand's autonomy level decides, with the routine
    rule computed in code (L4 runs only routine changes). 409 ``already_decided``,
    ``nothing_to_do``, ``gate_not_passed``, ``decision_stale``, ``decision_superseded``,
    ``not_reproducible``, ``no_expected_outcome`` and every refusal of an ad decision."""
    async with tenant_session(s.ctx, maker) as session:
        d, ad = await actions.request(session, s.ctx, s.brand_id, decision_id)
        asked = (
            None
            if ad.action_request_id is None
            else await session.get(ActionRequest, ad.action_request_id)
        )
        return DecisionRequestedOut(
            decision=_decision_out(d),
            ad_decision_id=ad.id,
            ad_decision_status=ad.status,
            gateway_decision=None if asked is None else asked.decision,
        )
