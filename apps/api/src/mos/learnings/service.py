"""Learning records (backlog 8.5.1): proposing a finding from its source in code, a
reviewer's verdict, and promotion into the brand's confirmed knowledge.

Proposing reads the source's stored rows and writes the statement from a template with
their numbers (no model writes a number or a word of it):

- ``experiment_analysis``: an accepted analysis that concluded ``winner`` or
  ``no_difference`` (an inconclusive or stopped-early test taught nothing: 409
  ``nothing_learned``). ``causal`` when the analysis is labelled ``experimental``,
  otherwise ``observational`` with the analysis's own reason.
- ``ad_decision`` or ``optimization_decision``: an evaluated decision whose observed
  outcome is known (``met`` true or false). An outcome that is ``unavailable`` teaches
  nothing (409 ``outcome_unavailable``): missing is never read as a negative result.
  Always ``observational``: one before-and-after reading is not a randomized test.

A person who is not the record's creator accepts or rejects it (403
``creator_cannot_review``; the database refuses it too). Promotion, by a person, writes a
``confirmed`` fact keyed ``learning.<id>`` through ``mos.knowledge.facts`` with
``source_ref`` pointing back at the record. Promotion checks again that a causal record's
analysis is still accepted and experimental (409 ``not_causal``), that the record is of the
organization's data realm (demo never mixes into live) and that it was accepted.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign, AdDecision
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import ChannelAdaptation
from mos.experiments.models import (
    Experiment,
    ExperimentAnalysis,
    ExperimentArm,
    ExperimentResult,
)
from mos.knowledge import facts
from mos.learnings.models import MAX_EVIDENCE, LearningRecord
from mos.measurement.registry import KpiDefinition, registry
from mos.optimization.models import OptimizationDecision
from mos.tenancy.models import Organization

SourceType = Literal["experiment_analysis", "ad_decision", "optimization_decision"]
Status = Literal["proposed", "accepted", "rejected", "promoted"]
LEARNED: Final = ("winner", "no_difference")
OBSERVATIONAL_WORDS: Final = (
    "We saw these happen together; we have not proven that one caused the other."
)
CAUSAL_WORDS: Final = "Shown by a randomized test that a reviewer accepted."
DECISION_REASON: Final = (
    "a before-and-after reading of one decision, not a randomized test (correlation only)"
)


def _num(value: Decimal | str | None, places: int = 2, *, signed: bool = False) -> str:
    if value is None:
        return "unknown"
    exact = Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
    return f"{exact:+f}" if signed else f"{exact:f}"


def _p(value: Decimal | None) -> str:
    if value is not None and value < Decimal("0.0001"):
        return "< 0.0001"
    return f"= {_num(value, 4)}"


def _raw(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


def _kpi(key: str, version: Any) -> KpiDefinition:
    kpi = registry().get(key, None if version is None else int(version))
    if kpi is None:
        raise ProblemError(409, "unknown_kpi", f"{key}@{version} is not in the registry")
    return kpi


@dataclass(frozen=True)
class Draft:
    statement: str
    figures: dict[str, Any]
    evidence_refs: list[str]
    classification: str
    classification_reason: str
    channel: str | None
    format: str | None
    audience: dict[str, Any] | None
    kpi_key: str
    data_realm: str


# --- from an accepted experiment analysis -------------------------------------------------


async def _from_analysis(session: AsyncSession, brand_id: UUID, analysis_id: UUID) -> Draft:
    row = await session.get(ExperimentAnalysis, analysis_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("analysis")
    if row.status != "accepted":
        raise ProblemError(
            409, "not_accepted", f"this analysis is {row.status}: only an accepted one teaches"
        )
    if row.conclusion not in LEARNED:
        raise ProblemError(
            409, "nothing_learned", f"a {row.conclusion} conclusion is not a finding"
        )
    experiment = await session.get(Experiment, row.experiment_id)
    assert experiment is not None  # noqa: S101 (same brand, foreign key)
    arms = {
        a.id: a
        for a in await session.scalars(
            select(ExperimentArm)
            .where(ExperimentArm.experiment_id == experiment.id)
            .order_by(ExperimentArm.position)
        )
    }
    results = list(
        await session.scalars(
            select(ExperimentResult)
            .where(ExperimentResult.analysis_id == row.id)
            .order_by(ExperimentResult.is_control.desc(), ExperimentResult.id)
        )
    )
    kpi = _kpi(experiment.kpi_key, experiment.kpi_version)
    unit = "percentage points" if experiment.test == "two_proportions" else kpi.unit
    control = next(arms[r.arm_id] for r in results if r.is_control)
    clauses = []
    for r in results:
        if r.is_control:
            continue
        confidence = _num(r.confidence * 100, 0) if r.confidence is not None else "unknown"
        clauses.append(
            f"{arms[r.arm_id].name} against {control.name}: {_num(r.effect, signed=True)} {unit} "
            f"({confidence}% interval {_num(r.ci_low)} to {_num(r.ci_high)}), "
            f"adjusted p {_p(r.p_adjusted)}"
        )
    if row.conclusion == "winner":
        assert row.winner_arm_id is not None  # noqa: S101 (the winner check)
        head = f"{arms[row.winner_arm_id].name} did best on {kpi.name}"
    else:
        head = f"no arm differed from {control.name} on {kpi.name} at the planned sample"
    causal = row.classification == "experimental"
    statement = f'Test "{experiment.name}": {head}. ' + "; ".join(clauses) + "."
    if not causal:
        statement += f" {OBSERVATIONAL_WORDS}"
    adaptations = [
        await session.get(ChannelAdaptation, a.adaptation_id)
        for a in arms.values()
        if a.adaptation_id is not None
    ]
    channels = {a.channel for a in adaptations if a is not None}
    formats = {a.format for a in adaptations if a is not None}
    figures = {
        "kpi_key": kpi.key,
        "kpi_version": kpi.version,
        "unit": unit,
        "test": experiment.test,
        "alpha": _raw(experiment.alpha),
        "conclusion": row.conclusion,
        "winner_arm_id": None if row.winner_arm_id is None else str(row.winner_arm_id),
        "sample_reached": row.sample_reached,
        "arms": [
            {
                "arm_id": str(r.arm_id),
                "name": arms[r.arm_id].name,
                "is_control": r.is_control,
                "sample": r.sample,
                "value": _raw(r.value),
                "effect": _raw(r.effect),
                "ci_low": _raw(r.ci_low),
                "ci_high": _raw(r.ci_high),
                "confidence": _raw(r.confidence),
                "p_value": _raw(r.p_value),
                "p_adjusted": _raw(r.p_adjusted),
                "probability_beats_control": _raw(r.probability_beats_control),
                "method": r.method,
            }
            for r in results
        ],
        "classification": "calculated",
    }
    refs = [
        f"experiment:{experiment.id}",
        f"experiment_analysis:{row.id}",
        f"kpi:{kpi.key}@{kpi.version}",
        *(f"experiment_result:{r.id}" for r in results),
    ]
    return Draft(
        statement=statement,
        figures=figures,
        evidence_refs=refs[:MAX_EVIDENCE],
        classification="causal" if causal else "observational",
        classification_reason=(
            "an accepted analysis of a randomized test"
            if causal
            else f"the analysis is observational: {row.classification_reason or 'not randomized'}"
        ),
        channel=channels.pop() if len(channels) == 1 else None,
        format=formats.pop() if len(formats) == 1 else None,
        audience=None,
        kpi_key=kpi.key,
        data_realm=row.data_realm,
    )


# --- from a decision's observed outcome -----------------------------------------------------


async def _from_decision(
    session: AsyncSession,
    brand_id: UUID,
    label: str,
    decision: AdDecision | OptimizationDecision,
    expected: dict[str, Any] | None,
) -> Draft:
    if decision.status != "evaluated" or decision.observed_outcome is None:
        raise ProblemError(409, "not_observed", "the decision's outcome is not observed yet")
    o = decision.observed_outcome
    if o.get("met") not in (True, False) or o.get("classification") == "unavailable":
        why = o.get("reason") or "its numbers are missing"
        raise ProblemError(
            409, "outcome_unavailable", f"the outcome is unavailable, so nothing is learned: {why}"
        )
    kpi = _kpi(str(o.get("kpi_key")), o.get("kpi_version"))
    campaign = await session.get(AdCampaign, decision.ad_campaign_id)
    assert campaign is not None  # noqa: S101 (same brand, foreign key)
    adaptation = await session.get(ChannelAdaptation, campaign.adaptation_id)
    after = o.get("after") or {}
    days = after.get("days_reported")
    if o.get("change_percent") is not None:
        change = _num(o["change_percent"], signed=True)
        seen = f"{kpi.name} changed {change}% against the days before"
    else:
        unit = campaign.currency if kpi.unit == "currency" else kpi.unit
        seen = f"{kpi.name} was {_num(after.get('value'))} {unit}"
    expected = expected or {}
    direction = str(expected.get("direction") or o.get("direction") or "")
    if direction in ("increase", "decrease"):
        wanted = f"{direction} by {expected.get('change_percent')}%"
    elif direction in ("at_most", "at_least"):
        wanted = f"{direction.replace('_', ' ')} {expected.get('target')}"
    else:
        wanted = "as proposed"
    over = f" over {days} days" if days is not None else ""
    verdict = "met" if o["met"] else "not met"
    statement = (
        f'{label} on campaign "{campaign.name}": {seen}{over} (expected: {wanted}); '
        f"{verdict}. {OBSERVATIONAL_WORDS}"
    )
    observations = [
        f"observation:{i}"
        for part in (o.get("after"), o.get("before"))
        if part
        for i in part.get("observation_ids", [])
    ]
    kind = "ad_decision" if isinstance(decision, AdDecision) else "optimization_decision"
    refs = [
        f"{kind}:{decision.id}",
        f"ad_campaign:{campaign.id}",
        f"kpi:{kpi.key}@{kpi.version}",
        *observations,
    ]
    figures = {
        "kpi_key": kpi.key,
        "kpi_version": kpi.version,
        "expected": expected,
        "after": after,
        "before": o.get("before"),
        "change_percent": o.get("change_percent"),
        "met": o["met"],
        "classification": o.get("classification"),
    }
    return Draft(
        statement=statement,
        figures=figures,
        evidence_refs=refs[:MAX_EVIDENCE],
        classification="observational",
        classification_reason=DECISION_REASON,
        channel=campaign.channel,
        format=adaptation.format if adaptation is not None else None,
        audience=campaign.audience or None,
        kpi_key=kpi.key,
        data_realm=str(o.get("data_realm") or campaign.data_realm),
    )


async def _draft(
    session: AsyncSession, brand_id: UUID, source: SourceType, source_id: UUID
) -> Draft:
    if source == "experiment_analysis":
        return await _from_analysis(session, brand_id, source_id)
    if source == "ad_decision":
        ad = await session.get(AdDecision, source_id)
        if ad is None or ad.brand_id != brand_id:
            raise not_found("decision")
        label = f'Ad decision "{ad.kind}"'
        return await _from_decision(session, brand_id, label, ad, ad.expected_outcome)
    opt = await session.get(OptimizationDecision, source_id)
    if opt is None or opt.brand_id != brand_id:
        raise not_found("decision")
    label = f'Optimization decision "{opt.chosen or opt.kind}"'
    return await _from_decision(session, brand_id, label, opt, opt.expected_outcome)


async def propose(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, source: SourceType, source_id: UUID
) -> LearningRecord:
    """Propose the finding of one source (see the module docstring). 409
    ``already_proposed`` when the source has a record already."""
    column = {
        "experiment_analysis": LearningRecord.experiment_analysis_id,
        "ad_decision": LearningRecord.ad_decision_id,
        "optimization_decision": LearningRecord.optimization_decision_id,
    }[source]
    existing = await session.scalar(select(LearningRecord.id).where(column == source_id))
    if existing is not None:
        raise ProblemError(
            409, "already_proposed", "this source has a learning already", {"id": str(existing)}
        )
    d = await _draft(session, brand_id, source, source_id)
    person = ctx.actor_type == "user" and ctx.user_id is not None
    row = LearningRecord(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        source_kind="experiment" if source == "experiment_analysis" else "decision_outcome",
        experiment_analysis_id=source_id if source == "experiment_analysis" else None,
        ad_decision_id=source_id if source == "ad_decision" else None,
        optimization_decision_id=source_id if source == "optimization_decision" else None,
        statement=d.statement,
        figures=d.figures,
        evidence_refs=d.evidence_refs,
        classification=d.classification,
        classification_reason=d.classification_reason,
        channel=d.channel,
        format=d.format,
        audience=d.audience,
        kpi_key=d.kpi_key,
        status="proposed",
        created_by_type="user" if person else ("agent" if ctx.actor_type == "agent" else "system"),
        created_by=ctx.user_id if person else None,
        data_realm=d.data_realm,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "learning.proposed",
        "learning_record",
        row.id,
        {
            "brand_id": str(brand_id),
            "source": source,
            "source_id": str(source_id),
            "classification": row.classification,
        },
    )
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, status: Status | None = None
) -> list[LearningRecord]:
    query = select(LearningRecord).where(LearningRecord.brand_id == brand_id)
    if status is not None:
        query = query.where(LearningRecord.status == status)
    return list(
        await session.scalars(
            query.order_by(LearningRecord.created_at.desc(), LearningRecord.id.desc())
        )
    )


async def get(session: AsyncSession, brand_id: UUID, learning_id: UUID) -> LearningRecord:
    row = await session.get(LearningRecord, learning_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("learning")
    return row


def _person(ctx: OrgContext, what: str) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", f"a person {what} a learning")
    return ctx.user_id


async def _locked(session: AsyncSession, brand_id: UUID, learning_id: UUID) -> LearningRecord:
    row = await session.get(LearningRecord, learning_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("learning")
    return row


async def review(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    learning_id: UUID,
    decision: Literal["accept", "reject"],
    note: str | None,
) -> LearningRecord:
    """A person who is not its creator accepts or rejects a proposed learning. 409
    ``not_proposed`` once reviewed; a rejection needs a reason (422)."""
    user = _person(ctx, "reviews")
    row = await _locked(session, brand_id, learning_id)
    if row.created_by == user:
        raise ProblemError(
            403, "creator_cannot_review", "you proposed this learning: someone else reviews it"
        )
    if row.status != "proposed":
        raise ProblemError(409, "not_proposed", f"this learning is {row.status}")
    note = (note or "").strip() or None
    if decision == "reject" and note is None:
        raise ProblemError(422, "validation_failed", "a rejection needs a reason")
    row.status = "accepted" if decision == "accept" else "rejected"
    row.reviewed_by, row.reviewed_at, row.review_note = user, datetime.now(UTC), note
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"learning.{row.status}",
        "learning_record",
        row.id,
        {"brand_id": str(brand_id), "classification": row.classification},
    )
    return row


def fact_key(row: LearningRecord) -> str:
    return f"learning.{row.id.hex}"


def fact_value(row: LearningRecord) -> dict[str, Any]:
    """What the brand's knowledge holds for a promoted learning."""
    return {
        "statement": row.statement,
        "classification": row.classification,
        "meaning": CAUSAL_WORDS if row.classification == "causal" else OBSERVATIONAL_WORDS,
        "kpi_key": row.kpi_key,
        "scope": {"channel": row.channel, "format": row.format, "audience": row.audience},
        "evidence_refs": list(row.evidence_refs),
        "learning_id": str(row.id),
    }


async def _still_causal(session: AsyncSession, row: LearningRecord) -> bool:
    if row.source_kind != "experiment" or row.experiment_analysis_id is None:
        return False
    analysis = await session.get(ExperimentAnalysis, row.experiment_analysis_id)
    return (
        analysis is not None
        and analysis.status == "accepted"
        and analysis.classification == "experimental"
    )


async def promote(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, learning_id: UUID
) -> LearningRecord:
    """Write an accepted learning into the brand's confirmed facts. 409 ``not_accepted``
    unless accepted (``already_promoted`` once promoted), ``not_causal`` when a causal
    record's analysis no longer backs it, ``realm_mismatch`` for demo data in a live
    organization."""
    _person(ctx, "promotes")
    row = await _locked(session, brand_id, learning_id)
    if row.status == "promoted":
        raise ProblemError(409, "already_promoted", "this learning is in the knowledge already")
    if row.status != "accepted":
        raise ProblemError(
            409, "not_accepted", f"this learning is {row.status}: a person accepts it first"
        )
    if row.classification == "causal" and not await _still_causal(session, row):
        raise ProblemError(
            409, "not_causal", "only an accepted randomized test's finding is causal"
        )
    org = await session.get(Organization, row.organization_id)
    if org is None or org.data_realm != row.data_realm:
        raise ProblemError(
            409, "realm_mismatch", "a learning from demo data never joins live knowledge"
        )
    fact = await facts.confirm(
        session,
        ctx,
        brand_id,
        fact_key(row),
        fact_value(row),
        f"learning_record:{row.id}",
    )
    row.status = "promoted"
    row.promoted_by, row.promoted_at = ctx.user_id, datetime.now(UTC)
    row.fact_id, row.fact_key = fact.id, fact.key
    await session.flush()
    await audit.record(
        session,
        ctx,
        "learning.promoted",
        "learning_record",
        row.id,
        {
            "brand_id": str(brand_id),
            "classification": row.classification,
            "fact_key": fact.key,
            "fact_version": fact.version,
        },
    )
    return row


async def promoted(session: AsyncSession, brand_id: UUID) -> list[LearningRecord]:
    """The brand's promoted learnings, newest first (for agent context)."""
    return list(
        await session.scalars(
            select(LearningRecord)
            .where(LearningRecord.brand_id == brand_id, LearningRecord.status == "promoted")
            .order_by(LearningRecord.promoted_at.desc(), LearningRecord.id.desc())
        )
    )
