"""Experiments (backlog 8.1.2, ``mos.experiments.service``): drafting a content A/B test
with its sample size, starting it through the Action Gateway (``experiment.start``) and
stopping it. Drafting, starting and stopping need ``planning.write``; reading needs
``brand.read``."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.experiments import service
from mos.experiments.models import Experiment, ExperimentArm

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["experiments"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Status = Literal["draft", "running", "stopped", "concluded"]


class ArmOut(BaseModel):
    id: UUID
    position: int
    name: str
    is_control: bool
    adaptation_id: UUID | None


class SampleSizeOut(BaseModel):
    per_arm: int = Field(description="Units of sample each arm needs, rounded up.")
    exact_per_arm: str = Field(description="Before rounding, as a decimal string.")
    unit: str = Field(description="One unit of sample: the KPI's trials input, or a post.")
    test: Literal["two_proportions", "two_means"]
    comparisons: int = Field(description="Arms compared with the control.")
    alpha_per_comparison: str
    method: str
    classification: Literal["calculated"] = "calculated"


class LookOut(BaseModel):
    information: float = Field(description="Fraction of the planned sample at this look.")
    cumulative_alpha: float
    alpha_spent: float
    z_boundary: float = Field(description="Stop at this look if |z| reaches this.")
    nominal_p: float


class ExperimentOut(BaseModel):
    id: UUID
    name: str
    hypothesis: str
    evidence_refs: list[str]
    kind: Literal["content", "paid"]
    kpi_key: str
    kpi_version: int
    baseline: str
    baseline_sd: str | None
    minimum_detectable_effect: str
    alpha: str
    power: str
    sample_size: SampleSizeOut
    stopping_rule: Literal["fixed_horizon", "obrien_fleming"]
    interim_looks: int | None
    boundaries: list[LookOut] | None = Field(description="O'Brien-Fleming looks, if any.")
    boundaries_method: str | None
    planned_start: date
    planned_end: date
    status: Status
    design_hash: str | None = Field(description="Set at start: the locked design's hash.")
    start_request_id: UUID | None = Field(description="The newest experiment.start request.")
    started_at: datetime | None
    started_by: UUID | None
    stopped_at: datetime | None
    stopped_by: UUID | None
    stop_reason: str | None
    created_by: UUID
    created_at: datetime
    data_realm: str
    arms: list[ArmOut]


class ReasonOut(BaseModel):
    step: str
    code: str
    message: str


class StartOut(BaseModel):
    decision: Literal["allow", "needs_approval", "deny"] = Field(
        description="allow: running now; needs_approval: start again once approved;"
        " deny: refused, see reasons."
    )
    reasons: list[ReasonOut]
    action_request_id: UUID | None
    experiment: ExperimentOut


class StopIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=1000)


def _num(value: Any) -> str:
    return format(value.normalize(), "f")


def experiment_out(row: Experiment, arms: list[ExperimentArm]) -> ExperimentOut:
    b = row.boundaries
    return ExperimentOut(
        id=row.id,
        name=row.name,
        hypothesis=row.hypothesis,
        evidence_refs=list(row.evidence_refs),
        kind=row.kind,
        kpi_key=row.kpi_key,
        kpi_version=row.kpi_version,
        baseline=_num(row.baseline),
        baseline_sd=None if row.baseline_sd is None else _num(row.baseline_sd),
        minimum_detectable_effect=_num(row.minimum_detectable_effect),
        alpha=_num(row.alpha),
        power=_num(row.power),
        sample_size=SampleSizeOut(
            per_arm=row.required_sample_per_arm,
            exact_per_arm=_num(row.exact_sample_per_arm),
            unit=row.sample_unit,
            test=row.test,
            comparisons=row.comparisons,
            alpha_per_comparison=_num(row.alpha / row.comparisons),
            method=row.sample_size_method,
        ),
        stopping_rule=row.stopping_rule,
        interim_looks=row.interim_looks,
        boundaries=None if b is None else [LookOut.model_validate(x) for x in b["looks"]],
        boundaries_method=None if b is None else str(b["method"]),
        planned_start=row.planned_start,
        planned_end=row.planned_end,
        status=row.status,
        design_hash=row.design_hash,
        start_request_id=row.start_request_id,
        started_at=row.started_at,
        started_by=row.started_by,
        stopped_at=row.stopped_at,
        stopped_by=row.stopped_by,
        stop_reason=row.stop_reason,
        created_by=row.created_by,
        created_at=row.created_at,
        data_realm=row.data_realm,
        arms=[
            ArmOut(
                id=a.id,
                position=a.position,
                name=a.name,
                is_control=a.is_control,
                adaptation_id=a.adaptation_id,
            )
            for a in arms
        ],
    )


@router.post("/experiments", response_model=ExperimentOut, status_code=201)
async def create_experiment(body: service.ExperimentIn, s: Write, maker: Maker) -> ExperimentOut:
    """Draft an experiment; the sample each arm needs is computed and stored with it.
    422 ``not_available_yet`` for a paid experiment, ``unknown_kpi``,
    ``unknown_evidence_ref``, ``unknown_adaptation``, ``baseline_sd_required`` or
    ``effect_out_of_range``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create(session, s.ctx, s.brand_id, body)
        return experiment_out(row, await service.arms_of(session, row.id))


@router.get("/experiments", response_model=list[ExperimentOut])
async def list_experiments(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query(description="Only this status.")] = None,
) -> list[ExperimentOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            experiment_out(row, await service.arms_of(session, row.id))
            for row in await service.listed(session, s.brand_id, status)
        ]


@router.get("/experiments/{experiment_id}", response_model=ExperimentOut)
async def get_experiment(experiment_id: UUID, s: Read, maker: Maker) -> ExperimentOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, experiment_id)
        return experiment_out(row, await service.arms_of(session, row.id))


@router.put("/experiments/{experiment_id}", response_model=ExperimentOut)
async def update_experiment(
    experiment_id: UUID, body: service.ExperimentIn, s: Write, maker: Maker
) -> ExperimentOut:
    """Replace a draft's design and arms; the sample size is computed again. 409
    ``design_locked`` once the experiment started."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.update(session, s.ctx, s.brand_id, experiment_id, body)
        return experiment_out(row, await service.arms_of(session, row.id))


@router.post("/experiments/{experiment_id}/start", response_model=StartOut)
async def start_experiment(experiment_id: UUID, s: Write, maker: Maker) -> StartOut:
    """Ask the Action Gateway for ``experiment.start``. Allowed: the design is locked and
    the experiment runs. Needs approval: it stays a draft; start again once a person (not
    you) approved. Refused: it stays a draft, with the gateway's reasons. 409
    ``design_locked`` once started, ``not_ready`` without two arms of approved
    adaptations and one control."""
    async with tenant_session(s.ctx, maker) as session:
        started = await service.start(session, s.ctx, s.brand_id, experiment_id)
        out = experiment_out(started.experiment, await service.arms_of(session, experiment_id))
    return StartOut(
        decision=started.decision,
        reasons=[ReasonOut.model_validate(r) for r in started.reasons],
        action_request_id=None if started.request is None else started.request.id,
        experiment=out,
    )


@router.post("/experiments/{experiment_id}/stop", response_model=ExperimentOut)
async def stop_experiment(
    experiment_id: UUID, body: StopIn, s: Write, maker: Maker
) -> ExperimentOut:
    """Stop a running experiment, with a reason. 409 ``not_running`` otherwise."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.stop(session, s.ctx, s.brand_id, experiment_id, body.reason)
        return experiment_out(row, await service.arms_of(session, row.id))
