"""Experiments: drafts, their start through the Action Gateway, and stopping (backlog 8.1.2).

A person drafts an experiment on a brand (``planning.write``): a hypothesis with its
evidence, the registry KPI that judges it, the effect it must detect, alpha, power, its
planned days, its stopping rule and its arms (each one of the brand's channel adaptations,
one of them the control). Every write of a draft computes the sample each arm needs
(``mos.experiments.design`` over ``mos.measurement.stats``) and stores it with the design.
Paid experiments are refused (422 ``not_available_yet``) until paid arms exist (7.4.2
part 2).

Starting asks the Action Gateway for ``experiment.start`` as the person, in the
``experimentation`` department: a pause, a missing permission or a policy rule refuses it
or holds it for an approver who is not the requester. Allowed, the design is locked with
its hash and the experiment runs. Held, it stays a draft: once approved, starting again
with the same design runs it (the approval is bound to the design hash); a changed design,
a rejection, an expiry or a refusal makes the next start a new request. A running
experiment's design cannot change (409 ``design_locked``; a database trigger refuses it
too). A person stops a running experiment with a reason.

Seam for the analysis (8.1.3): ``locked_design`` returns a started experiment with its
arms after checking the stored rows still give the locked hash; the analysis reads each
arm's posts (the publications of its adaptation) from ``measurement`` and is the only
step that marks an experiment ``concluded``.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import ChannelAdaptation
from mos.experiments import design
from mos.experiments.models import MAX_ARMS, MAX_EVIDENCE, MAX_LOOKS, Experiment, ExperimentArm
from mos.governance import approvals
from mos.governance import service as governance
from mos.governance.models import ActionRequest
from mos.measurement.models import MetricCalculation, MetricObservation
from mos.measurement.registry import registry
from mos.opportunities.models import ContentOpportunity
from mos.research.models import ResearchFinding
from mos.tenancy.models import Organization

ACTION_TYPE: Final = "experiment.start"
DEPARTMENT: Final = "experimentation"
REF = re.compile(
    r"^(?:(kpi|calculation|observation|finding|opportunity):([A-Za-z0-9_.:-]{1,120})"
    r"|(https://[^\s]{4,490}))$"
)
DECIMAL = r"^\d{1,12}(\.\d{1,6})?$"


class ArmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    is_control: bool = False
    adaptation_id: UUID = Field(description="The channel adaptation whose posts are this arm.")

    @field_validator("name")
    @classmethod
    def _named(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("an arm needs a name")
        return v


class ExperimentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field(min_length=10, max_length=2000)
    evidence_refs: list[str] = Field(
        min_length=1,
        max_length=MAX_EVIDENCE,
        description="kpi:, calculation:, observation:, finding: or opportunity: and its key"
        " or id, or an https address.",
    )
    kind: Literal["content", "paid"] = "content"
    kpi_key: str = Field(min_length=1, max_length=64)
    kpi_version: int | None = Field(default=None, ge=1, description="Default: the newest.")
    baseline: str = Field(
        pattern=DECIMAL,
        description="The control's expected value in the KPI's unit (percent for a share).",
    )
    baseline_sd: str | None = Field(
        default=None,
        pattern=DECIMAL,
        description="Standard deviation per post; only for a KPI compared as a mean.",
    )
    minimum_detectable_effect: str = Field(
        pattern=DECIMAL,
        description="The smallest absolute change worth detecting, in the KPI's unit"
        " (percentage points for a share), in the KPI's better direction.",
    )
    alpha: str = Field(default="0.05", pattern=DECIMAL)
    power: str = Field(default="0.8", pattern=DECIMAL)
    stopping_rule: Literal["fixed_horizon", "obrien_fleming"] = "fixed_horizon"
    interim_looks: int | None = Field(default=None, ge=2, le=MAX_LOOKS)
    planned_start: date
    planned_end: date
    arms: list[ArmIn] = Field(default_factory=list, max_length=MAX_ARMS)

    @field_validator("evidence_refs")
    @classmethod
    def _refs(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(x.strip() for x in v))
        bad = [x for x in out if not REF.match(x)]
        if bad:
            raise ValueError(
                f"not an evidence ref: {bad[0]!r} (kpi:, calculation:, observation:,"
                " finding: or opportunity: and its key or id, or an https address)"
            )
        return out


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


async def _check_refs(session: AsyncSession, brand_id: UUID, refs: list[str]) -> None:
    """Every evidence ref names something the organization has (row-level security keeps
    the lookups in it); 422 ``unknown_evidence_ref`` names the first that does not."""
    models: dict[str, Any] = {
        "calculation": MetricCalculation,
        "observation": MetricObservation,
        "finding": ResearchFinding,
        "opportunity": ContentOpportunity,
    }
    for ref in refs:
        m = REF.match(ref)
        if m is None:
            raise ProblemError(422, "unknown_evidence_ref", f"not an evidence ref: {ref}")
        kind, key = m.group(1), m.group(2)
        if kind is None:
            continue  # an https address
        if kind == "kpi":
            if key in registry():
                continue
            raise ProblemError(422, "unknown_evidence_ref", f"no KPI {key!r}", {"ref": ref})
        try:
            ident = UUID(key)
        except ValueError:
            raise ProblemError(
                422, "unknown_evidence_ref", f"{kind} refs name an id: {ref}", {"ref": ref}
            ) from None
        row = await session.get(models[kind], ident)
        scoped = getattr(row, "brand_id", brand_id) in (brand_id, None)
        if row is None or not scoped:
            raise ProblemError(422, "unknown_evidence_ref", f"no {kind} {key}", {"ref": ref})


async def _check_arms(
    session: AsyncSession, brand_id: UUID, arms: list[ArmIn], realm: str
) -> list[ChannelAdaptation]:
    if len({a.name.lower() for a in arms}) != len(arms):
        raise ProblemError(422, "validation_failed", "arm names must differ")
    if len({a.adaptation_id for a in arms}) != len(arms):
        raise ProblemError(422, "validation_failed", "each arm is a different adaptation")
    if sum(a.is_control for a in arms) > 1:
        raise ProblemError(422, "validation_failed", "only one arm is the control")
    found = []
    for arm in arms:
        row = await session.get(ChannelAdaptation, arm.adaptation_id)
        if row is None or row.brand_id != brand_id:
            raise ProblemError(
                422,
                "unknown_adaptation",
                "an arm names an adaptation the brand does not have",
                {"adaptation_id": str(arm.adaptation_id)},
            )
        if row.data_realm != realm:
            raise ProblemError(
                422, "realm_mismatch", "an arm's adaptation is in another data realm"
            )
        found.append(row)
    return found


def _design_fields(row: Experiment) -> dict[str, Any]:
    """Every design column, as the hash covers it."""
    return {
        "name": row.name,
        "hypothesis": row.hypothesis,
        "evidence_refs": list(row.evidence_refs),
        "kind": row.kind,
        "kpi_key": row.kpi_key,
        "kpi_version": row.kpi_version,
        "test": row.test,
        "sample_unit": row.sample_unit,
        "baseline": row.baseline,
        "baseline_sd": row.baseline_sd,
        "minimum_detectable_effect": row.minimum_detectable_effect,
        "alpha": row.alpha,
        "power": row.power,
        "comparisons": row.comparisons,
        "required_sample_per_arm": row.required_sample_per_arm,
        "sample_size_method": row.sample_size_method,
        "stopping_rule": row.stopping_rule,
        "interim_looks": row.interim_looks,
        "planned_start": row.planned_start.isoformat(),
        "planned_end": row.planned_end.isoformat(),
    }


def hash_of(row: Experiment, arms: list[ExperimentArm]) -> str:
    return design.design_hash(
        _design_fields(row),
        [design.ArmDesign(a.position, a.name, a.is_control, a.adaptation_id) for a in arms],
    )


async def _apply(
    session: AsyncSession, ctx: OrgContext, row: Experiment, body: ExperimentIn
) -> None:
    if body.kind == "paid":
        raise ProblemError(
            422,
            "not_available_yet",
            "paid experiments need paid arms (backlog 7.4.2 part 2); test content for now",
        )
    if body.planned_end < body.planned_start:
        raise ProblemError(422, "validation_failed", "planned_end is before planned_start")
    kpi = registry().get(body.kpi_key, body.kpi_version)
    if kpi is None:
        raise ProblemError(
            422, "unknown_kpi", f"no KPI {body.kpi_key} in the registry", {"kpi": body.kpi_key}
        )
    await _check_refs(session, row.brand_id, body.evidence_refs)
    await _check_arms(session, row.brand_id, body.arms, row.data_realm)
    try:
        planned = design.plan(
            kpi,
            design.Inputs(
                baseline=Decimal(body.baseline),
                baseline_sd=_dec(body.baseline_sd),
                minimum_detectable_effect=Decimal(body.minimum_detectable_effect),
                alpha=Decimal(body.alpha),
                power=Decimal(body.power),
                arms=len(body.arms),
                stopping_rule=body.stopping_rule,
                interim_looks=body.interim_looks,
            ),
        )
    except design.DesignError as exc:
        raise ProblemError(422, exc.code, str(exc)) from None
    row.name = body.name.strip()
    row.hypothesis = body.hypothesis.strip()
    row.evidence_refs = body.evidence_refs
    row.kind = body.kind
    row.kpi_key, row.kpi_version = kpi.key, kpi.version
    row.test = planned.comparison.test
    row.sample_unit = planned.comparison.sample_unit
    row.baseline = Decimal(body.baseline)
    row.baseline_sd = _dec(body.baseline_sd)
    row.minimum_detectable_effect = Decimal(body.minimum_detectable_effect)
    row.alpha, row.power = Decimal(body.alpha), Decimal(body.power)
    row.comparisons = planned.comparisons
    row.required_sample_per_arm = planned.required_per_arm
    row.exact_sample_per_arm = Decimal(str(round(planned.exact_per_arm, 4)))
    row.sample_size_method = planned.method
    row.stopping_rule = body.stopping_rule
    row.interim_looks = body.interim_looks
    row.boundaries = planned.boundaries
    row.planned_start, row.planned_end = body.planned_start, body.planned_end
    session.add(row)
    await session.flush()
    await session.execute(delete(ExperimentArm).where(ExperimentArm.experiment_id == row.id))
    for i, arm in enumerate(body.arms):
        session.add(
            ExperimentArm(
                organization_id=ctx.org_id,
                brand_id=row.brand_id,
                experiment_id=row.id,
                position=i,
                name=arm.name,
                is_control=arm.is_control,
                adaptation_id=arm.adaptation_id,
            )
        )
    await session.flush()


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person designs and starts experiments")
    return ctx.user_id


def _audit_data(row: Experiment) -> dict[str, Any]:
    return {
        "kind": row.kind,
        "kpi": f"{row.kpi_key}@{row.kpi_version}",
        "required_sample_per_arm": row.required_sample_per_arm,
        "sample_size_method": row.sample_size_method,
        "stopping_rule": row.stopping_rule,
        "status": row.status,
    }


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: ExperimentIn
) -> Experiment:
    user = _person(ctx)
    org = await session.get(Organization, ctx.org_id)
    if org is None:
        raise not_found("organization")
    row = Experiment(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        status="draft",
        start_attempts=0,
        created_by=user,
        data_realm=org.data_realm,
    )
    await _apply(session, ctx, row, body)
    await audit.record(session, ctx, "experiment.created", "experiment", row.id, _audit_data(row))
    return row


async def _locked(session: AsyncSession, brand_id: UUID, experiment_id: UUID) -> Experiment:
    row = await session.get(Experiment, experiment_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("experiment")
    return row


def _design_locked(row: Experiment) -> ProblemError:
    return ProblemError(
        409,
        "design_locked",
        f"the experiment is {row.status}: its design was locked when it started",
        {"design_hash": row.design_hash},
    )


async def update(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, experiment_id: UUID, body: ExperimentIn
) -> Experiment:
    """Replace a draft's design. 409 ``design_locked`` once it started."""
    _person(ctx)
    row = await _locked(session, brand_id, experiment_id)
    if row.status != "draft":
        raise _design_locked(row)
    await _apply(session, ctx, row, body)
    await audit.record(session, ctx, "experiment.updated", "experiment", row.id, _audit_data(row))
    return row


async def get(session: AsyncSession, brand_id: UUID, experiment_id: UUID) -> Experiment:
    row = await session.get(Experiment, experiment_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("experiment")
    return row


async def arms_of(session: AsyncSession, experiment_id: UUID) -> list[ExperimentArm]:
    return list(
        await session.scalars(
            select(ExperimentArm)
            .where(ExperimentArm.experiment_id == experiment_id)
            .order_by(ExperimentArm.position)
        )
    )


async def listed(
    session: AsyncSession, brand_id: UUID, status: str | None = None
) -> list[Experiment]:
    query = select(Experiment).where(Experiment.brand_id == brand_id)
    if status is not None:
        query = query.where(Experiment.status == status)
    return list(
        await session.scalars(query.order_by(Experiment.created_at.desc(), Experiment.id.desc()))
    )


@dataclass(frozen=True)
class Started:
    experiment: Experiment
    request: ActionRequest | None
    # allow: running now; needs_approval: waiting for an approver; deny: refused.
    decision: str
    reasons: list[dict[str, Any]]


def _ready(
    row: Experiment, arms: list[ExperimentArm], adaptations: list[ChannelAdaptation]
) -> None:
    problems = []
    if len(arms) < 2:
        problems.append("an experiment needs at least two arms")
    if sum(a.is_control for a in arms) != 1:
        problems.append("exactly one arm is the control")
    if any(a.status != "approved" for a in adaptations):
        problems.append("every arm's adaptation must be approved")
    if row.comparisons != max(1, len(arms) - 1):
        problems.append("the sample size was planned for another number of arms")
    if problems:
        raise ProblemError(409, "not_ready", "; ".join(problems), {"problems": problems})


def _request_in(row: Experiment, digest: str) -> governance.ActionRequestIn:
    return governance.ActionRequestIn(
        brand_id=row.brand_id,
        action_type=ACTION_TYPE,
        department=DEPARTMENT,
        idempotency_key=f"experiment-start:{row.id}:{row.start_attempts}",
        payload={
            "experiment_id": str(row.id),
            "kind": row.kind,
            "kpi": f"{row.kpi_key}@{row.kpi_version}",
            "design_hash": digest,
            "required_sample_per_arm": row.required_sample_per_arm,
            "planned_start": row.planned_start.isoformat(),
            "planned_end": row.planned_end.isoformat(),
        },
        target_ref={"experiment_id": str(row.id)},
    )


async def start(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, experiment_id: UUID
) -> Started:
    """Ask the gateway to start a draft (see the module docstring). 409 ``design_locked``
    when it already started, ``not_ready`` when its arms cannot run."""
    user = _person(ctx)
    row = await _locked(session, brand_id, experiment_id)
    if row.status != "draft":
        raise _design_locked(row)
    arms = await arms_of(session, row.id)
    adaptations = [
        a
        for a in [
            await session.get(ChannelAdaptation, arm.adaptation_id)
            for arm in arms
            if arm.adaptation_id is not None
        ]
        if a is not None
    ]
    _ready(row, arms, adaptations)
    digest = hash_of(row, arms)

    if row.start_request_id is not None:
        previous = await session.get(ActionRequest, row.start_request_id)
        assert previous is not None  # noqa: S101 (foreign key)
        same = previous.payload.get("design_hash") == digest
        if same and previous.decision == "needs_approval":
            ok = await approvals.authorize(
                session, ctx, previous.id, governance.payload_hash(_request_in(row, digest))
            )
            if isinstance(ok, approvals.Authorized):
                return await _run(session, ctx, row, previous, digest, user)
            if ok.code == "approval_pending":
                return Started(row, previous, "needs_approval", list(previous.reasons))
        elif not same and previous.decision == "needs_approval":
            # The design changed while it waited: the old approval no longer applies.
            await approvals.authorize(session, ctx, previous.id, "changed")

    row.start_attempts += 1
    submitted = await governance.submit(
        session, ctx, _request_in(row, digest), governance.user_requester(ctx)
    )
    request = submitted.request
    row.start_request_id = request.id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "experiment.start_requested",
        "experiment",
        row.id,
        {
            "action_request_id": str(request.id),
            "decision": request.decision,
            "design_hash": digest,
            "attempt": row.start_attempts,
        },
    )
    if request.decision == "allow":
        return await _run(session, ctx, row, request, digest, user)
    return Started(row, request, request.decision, list(request.reasons))


async def _run(
    session: AsyncSession,
    ctx: OrgContext,
    row: Experiment,
    request: ActionRequest,
    digest: str,
    user: UUID,
) -> Started:
    row.status = "running"
    row.design_hash = digest
    row.started_at = datetime.now(UTC)
    row.started_by = user
    await session.flush()
    await audit.record(
        session,
        ctx,
        "experiment.started",
        "experiment",
        row.id,
        {**_audit_data(row), "design_hash": digest, "action_request_id": str(request.id)},
    )
    return Started(row, request, "allow", list(request.reasons))


async def stop(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, experiment_id: UUID, reason: str
) -> Experiment:
    """A person stops a running experiment, with a reason. 409 ``not_running`` otherwise."""
    user = _person(ctx)
    reason = reason.strip()
    if not reason:
        raise ProblemError(422, "validation_failed", "say why the experiment stops")
    row = await _locked(session, brand_id, experiment_id)
    if row.status != "running":
        raise ProblemError(409, "not_running", f"the experiment is {row.status}")
    row.status = "stopped"
    row.stopped_at = datetime.now(UTC)
    row.stopped_by = user
    row.stop_reason = reason
    await session.flush()
    await audit.record(
        session,
        ctx,
        "experiment.stopped",
        "experiment",
        row.id,
        {**_audit_data(row), "reason": reason},
    )
    return row


@dataclass(frozen=True)
class LockedDesign:
    experiment: Experiment
    arms: list[ExperimentArm]


async def locked_design(session: AsyncSession, brand_id: UUID, experiment_id: UUID) -> LockedDesign:
    """A started experiment and its arms, for the analysis (8.1.3). 409 ``not_started`` for
    a draft; 409 ``design_changed`` if the stored rows no longer give the locked hash."""
    row = await get(session, brand_id, experiment_id)
    if row.status == "draft" or row.design_hash is None:
        raise ProblemError(409, "not_started", "a draft has no locked design yet")
    arms = await arms_of(session, row.id)
    if hash_of(row, arms) != row.design_hash:
        raise ProblemError(409, "design_changed", "the stored design differs from its lock")
    return LockedDesign(row, arms)
