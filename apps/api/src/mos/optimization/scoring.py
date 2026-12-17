"""Decision scoring for a paid campaign (backlog 8.2.2, P8 exit criterion 4).

Deterministic code, no model (constraint 3). The sufficiency gate (``gates``) runs first:
when it fails, the decision is ``insufficient_data`` and proposes nothing. Otherwise:

- **candidates**: keep, scale down, scale up and pause, each a budget multiplier
  (``Model.multipliers``); a swap only when the campaign has ad sets to swap between (the
  product keeps none yet, so it is skipped with the reason);
- **expected values**: per day, from the campaign's own reported totals (each metric's
  daily average over the days it was reported). Spend follows the budget; delivered
  volume (impressions, clicks, conversions...) follows it with diminishing returns,
  ``multiplier ** elasticity``. Each objective KPI is then computed with its registry
  formula over those inputs (money in minor units). A KPI the campaign's numbers cannot
  give is unavailable with the reason (missing is never zero) and carries no score; under
  a pause nothing is delivered, so a rate KPI is ``not_applicable`` there;
- **uncertainty**: a KPI's relative standard error is that of its rarest count input:
  the Wilson interval (``mos.measurement.stats``) of that count over its exposure (clicks
  over impressions, conversions over clicks), or a Poisson ``1 / sqrt(n)`` for a count with
  no exposure (impressions);
- **score**: each KPI's expected change from keeping the campaign as it is, divided by
  that standard error, signed so that better is positive, averaged per objective and
  weighted by the brand's current normalized objective weights. Keep scores 0;
- **floors**: a candidate whose expected value of a KPI is past that KPI's floor (a rate;
  a floor on a total over the objective's period is not checked against one campaign's
  day) is excluded with the reason. Floors are never traded away;
- **hysteresis**: a candidate other than keep is chosen only once it beats keep by the
  margin (``Settings.optimization_switch_margin``) in ``required_wins`` evaluations in a
  row, counted from the stored decisions on the same campaign. When keep itself breaches a
  floor, the best candidate that keeps every floor is chosen at once.

Everything scored is stored with the decision (``Inputs``), so replaying it gives the same
scores and choice. This only proposes: nothing is asked of the Action Gateway here (8.4.1).
"""

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads.models import AdCampaign
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.integrations.models import IntegrationAccount
from mos.measurement import ads as ad_numbers
from mos.measurement import stats
from mos.measurement.formula import Unavailable
from mos.measurement.registry import KpiDefinition, registry
from mos.objectives.models import BusinessObjective, ObjectiveWeight, ObjectiveWeightSet
from mos.objectives.service import targets_for
from mos.optimization import gates
from mos.optimization.models import OptimizationDecision

METHOD: Final = "decision_score@1"
PROPOSED: Final = "optimization.decision.proposed"
# Ties go to the least disruptive candidate.
ORDER: Final = ("keep", "scale_down", "scale_up", "pause")
WITHIN_DAYS: Final = 7
# The counts and amounts an ad account's numbers may hold for a campaign.
METRICS: Final = (
    "spend",
    "impressions",
    "clicks",
    "engagements",
    "conversions",
    "acquisition_actions",
    "leads",
    "attributed_revenue",
)
# What each count is a share of, for its Wilson interval.
EXPOSURE: Final = {
    "clicks": "impressions",
    "engagements": "impressions",
    "conversions": "clicks",
    "acquisition_actions": "clicks",
    "leads": "clicks",
}
# Follows the budget one to one; everything else with diminishing returns.
LINEAR: Final = frozenset({"spend"})
# A campaign not running cannot be scaled or paused.
NOT_RUNNING: Final = ("paused", "ended", "cancelled", "failed")
SCORE_PLACES: Final = Decimal("0.000001")
VALUE_PLACES: Final = Decimal("0.000001")
REL_PLACES: Final = Decimal("0.00000001")
PRECISION: Final = 28

Kind = Literal["insufficient_data", "hold", "change"]


# The inputs, stored with the decision.


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Model(_Frozen):
    """The method's assumptions, stored so a replay uses the same ones."""

    multipliers: dict[str, str] = {
        "keep": "1",
        "scale_down": "0.8",
        "scale_up": "1.2",
        "pause": "0",
    }
    elasticity: str = "0.8"
    confidence: str = "0.95"
    required_wins: int = 2
    margin: str


class Total(_Frozen):
    """A metric summed over the days the platform reported it (None: never reported)."""

    value: str | None
    days_reported: int
    days: int
    reason: str | None = None


class Goal(_Frozen):
    kpi_key: str
    kpi_version: int
    floor: str | None
    currency: str | None


class Objective(_Frozen):
    objective_id: str
    name: str
    weight: str
    goals: list[Goal]


class Previous(_Frozen):
    decision_id: str
    challenger: str | None
    streak: int


class Inputs(_Frozen):
    currency: str
    totals: dict[str, Total]
    objectives: list[Objective]
    weights_version: int
    ad_sets: int = 0
    previous: Previous | None
    model: Model


@dataclass(frozen=True)
class Scored:
    kind: Kind
    candidates: list[dict[str, Any]]
    chosen: str | None
    challenger: str | None
    streak: int
    rationale: str
    reasons: list[dict[str, Any]] = field(default_factory=list)
    expected_outcome: dict[str, Any] | None = None


# Scoring (pure: the same inputs give the same result).


def _q(value: Decimal, places: Decimal) -> Decimal:
    return value.quantize(places)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _per_day(totals: dict[str, Total]) -> dict[str, Decimal]:
    return {
        key: Decimal(t.value) / t.days_reported
        for key, t in sorted(totals.items())
        if t.value is not None and t.days_reported > 0
    }


def _project(per_day: dict[str, Decimal], m: Decimal, elasticity: Decimal) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for key, v in per_day.items():
        if m == 1:
            factor = Decimal(1)
        elif m == 0:
            factor = Decimal(0)
        else:
            factor = m if key in LINEAR else m**elasticity
        out[key] = v * factor
    return out


def _value(kpi: KpiDefinition, inputs: dict[str, Decimal]) -> tuple[Decimal | None, str | None]:
    missing = sorted(set(kpi.inputs) - set(inputs))
    if missing:
        return None, f"The campaign's numbers hold no {', '.join(missing)}."
    try:
        v = kpi.parsed.evaluate({k: inputs[k] for k in kpi.inputs})
    except Unavailable as exc:
        return None, exc.reason
    return _q(v, VALUE_PLACES), None


def _relative_error(
    kpi: KpiDefinition, totals: dict[str, Total], confidence: Decimal
) -> tuple[Decimal | None, str | None]:
    """The KPI's relative standard error: that of its rarest count input."""
    counts = sorted(n for n, unit in kpi.inputs.items() if unit == "count")
    if not counts:
        return None, f"{kpi.key} has no count to measure its uncertainty by."
    known: list[tuple[int, str]] = []
    for name in counts:
        t = totals.get(name)
        if t is None or t.value is None:
            return None, f"No {name} were reported."
        known.append((int(Decimal(t.value)), name))
    events, name = min(known)
    if events <= 0:
        return None, f"No {name} yet: its uncertainty is not known."
    exposure = EXPOSURE.get(name)
    shown = totals.get(exposure) if exposure else None
    trials = int(Decimal(shown.value)) if shown is not None and shown.value is not None else None
    if trials is not None and trials >= events:
        conf = float(confidence)
        interval = stats.wilson_interval(events, trials, confidence=conf)
        z = stats.normal_ppf(1.0 - (1.0 - conf) / 2.0)
        rel = (interval.upper - interval.lower) / (2.0 * z) / interval.estimate
    else:
        rel = 1.0 / math.sqrt(events)
    return _q(Decimal(repr(rel)), REL_PLACES), None


def _metric(
    kpi: KpiDefinition,
    value: Decimal | None,
    reason: str | None,
    currency: str,
    classification: str,
) -> dict[str, Any]:
    """A value in the MetricValue envelope's shape (per day)."""
    return {
        "kpi": kpi.key,
        "version": kpi.version,
        "status": "ok" if value is not None else "unavailable",
        "value": _text(value),
        "unit": kpi.unit,
        "currency": currency if kpi.unit == "currency" else None,
        "classification": classification if value is not None else "unavailable",
        "reason": reason,
    }


@dataclass
class _Keep:
    kpi: KpiDefinition
    value: Decimal | None
    reason: str | None
    rel: Decimal | None
    rel_reason: str | None


def _breach(kpi: KpiDefinition, value: Decimal, floor: Decimal) -> bool:
    if kpi.direction == "higher_is_better":
        return value < floor
    return value > floor


def _candidate(
    name: str, inp: Inputs, per_day: dict[str, Decimal], keeps: dict[tuple[int, int], _Keep]
) -> tuple[dict[str, Any], Decimal]:
    m = Decimal(inp.model.multipliers[name])
    projected = _project(per_day, m, Decimal(inp.model.elasticity))
    kpis: list[dict[str, Any]] = []
    floors: list[dict[str, Any]] = []
    total = Decimal(0)
    covered = Decimal(0)
    for oi, obj in enumerate(inp.objectives):
        zs: list[Decimal] = []
        for gi, g in enumerate(obj.goals):
            keep = keeps[(oi, gi)]
            kpi = keep.kpi
            entry: dict[str, Any] = {"objective_id": obj.objective_id, "kpi_key": kpi.key}
            floor_entry: dict[str, Any] = {
                "objective_id": obj.objective_id,
                "kpi_key": kpi.key,
                "floor": g.floor,
                "expected": None,
            }
            if keep.value is None:
                entry |= {
                    "status": "unavailable",
                    "expected": _metric(kpi, None, keep.reason, inp.currency, "forecast"),
                    "change": None,
                    "z": None,
                    "reason": keep.reason,
                }
                kpis.append(entry)
                if g.floor is not None:
                    floors.append(floor_entry | {"status": "not_checked", "reason": keep.reason})
                continue
            value, why = _value(kpi, projected)
            cls = "calculated" if name == "keep" else "forecast"
            entry["expected"] = _metric(kpi, value, why, inp.currency, cls)
            if value is None:
                why = "Nothing would be delivered." if m == 0 else why
                entry |= {"status": "not_applicable", "change": None, "z": None, "reason": why}
                kpis.append(entry)
                if g.floor is not None:
                    floors.append(floor_entry | {"status": "not_applicable", "reason": why})
                continue
            delta = value - keep.value
            sign = 1 if kpi.direction == "higher_is_better" else -1
            if delta == 0:
                z: Decimal | None = Decimal(0)
                reason = None
            elif keep.rel is None or keep.value == 0:
                z, reason = None, keep.rel_reason or "Its uncertainty is not known."
            else:
                z = _q(sign * delta / (keep.rel * abs(keep.value)), SCORE_PLACES)
                reason = None
            entry |= {
                "status": "scored" if z is not None else "unavailable",
                "change": str(_q(delta, VALUE_PLACES)),
                "relative_error": _text(keep.rel),
                "z": _text(z),
                "reason": reason,
            }
            kpis.append(entry)
            if z is not None:
                zs.append(z)
            if g.floor is None:
                continue
            if kpi.aggregation == "sum":
                why = "A floor on a total over the objective's period is not checked per day."
                floors.append(floor_entry | {"status": "not_checked", "reason": why})
            elif kpi.unit == "currency" and g.currency not in (None, inp.currency):
                why = f"The floor is in {g.currency}; the campaign spends {inp.currency}."
                floors.append(floor_entry | {"status": "not_checked", "reason": why})
            else:
                breached = _breach(kpi, value, Decimal(g.floor))
                floors.append(
                    floor_entry
                    | {
                        "expected": str(value),
                        "status": "breached" if breached else "kept",
                        "reason": (
                            f"Its expected {kpi.key} ({value}) is past the floor of {g.floor}."
                            if breached
                            else None
                        ),
                    }
                )
        if zs:
            weight = Decimal(obj.weight)
            total += weight * (sum(zs, Decimal(0)) / len(zs))
            covered += weight
    score = _q(total, SCORE_PLACES)
    breaches = [f for f in floors if f["status"] == "breached"]
    spend = projected.get("spend")
    out = {
        "name": name,
        "multiplier": str(m),
        "status": "excluded" if breaches else "scored",
        "score": str(score),
        "weight_covered": str(covered),
        "spend_per_day_minor": None if spend is None else int(spend.to_integral_value()),
        "currency": inp.currency,
        "kpis": kpis,
        "floors": floors,
        "reason": breaches[0]["reason"] if breaches else None,
    }
    return out, covered


def _wins(n: int) -> str:
    return "1 evaluation" if n == 1 else f"{n} evaluations"


def score(inp: Inputs) -> Scored:
    """Score the candidates over stored inputs and choose, with hysteresis."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return _score(inp)


def _score(inp: Inputs) -> Scored:
    reg = registry()
    per_day = _per_day(inp.totals)
    keeps: dict[tuple[int, int], _Keep] = {}
    for oi, obj in enumerate(inp.objectives):
        for gi, g in enumerate(obj.goals):
            kpi = reg.get(g.kpi_key, g.kpi_version)
            if kpi is None:
                raise ValueError(f"unknown KPI {g.kpi_key} v{g.kpi_version}")
            value, why = _value(kpi, per_day)
            if (
                value is not None
                and kpi.unit == "currency"
                and g.currency
                not in (
                    None,
                    inp.currency,
                )
            ):
                value, why = (
                    None,
                    f"The goal is in {g.currency}; the campaign spends {inp.currency}.",
                )
            rel, rel_why = _relative_error(kpi, inp.totals, Decimal(inp.model.confidence))
            keeps[(oi, gi)] = _Keep(kpi, value, why, rel, rel_why)

    candidates: list[dict[str, Any]] = []
    covered = Decimal(0)
    for name in ORDER:
        c, cov = _candidate(name, inp, per_day, keeps)
        candidates.append(c)
        if name == "keep":
            covered = cov
    if inp.ad_sets < 2:
        why = "The campaign has no ad sets to swap between."
        candidates.append({"name": "swap", "status": "skipped", "score": None, "reason": why})

    if covered == 0:
        why = "None of the brand's weighted objectives has a KPI this campaign's numbers give."
        return Scored(
            "insufficient_data",
            candidates,
            None,
            None,
            0,
            "Nothing to score yet: " + why,
            [{"code": "nothing_to_score", "message": why}],
        )

    by = {c["name"]: c for c in candidates}
    keep = by["keep"]
    eligible = [c for c in candidates if c["status"] == "scored"]
    if not eligible:  # pause keeps every floor it can be judged by; kept for safety
        why = "Every candidate is past a floor."
        return Scored(
            "insufficient_data",
            candidates,
            None,
            None,
            0,
            why,
            [{"code": "no_candidate", "message": why}],
        )
    best = max(eligible, key=lambda c: (Decimal(c["score"]), -ORDER.index(c["name"])))
    margin = Decimal(inp.model.margin)
    need = inp.model.required_wins
    prev = inp.previous
    lead = Decimal(best["score"]) - Decimal(keep["score"])

    def streak_of(challenger: str | None) -> int:
        if challenger is None:
            return 0
        if prev is not None and prev.challenger == challenger:
            return prev.streak + 1
        return 1

    if keep["status"] != "scored":
        challenger = best["name"]
        streak = streak_of(challenger)
        chosen = challenger
        rationale = (
            f"Keeping it as it is would breach a floor ({keep['reason']}); {chosen} is the "
            f"best candidate that keeps every floor (score {best['score']}), chosen at once: "
            "floors are never traded away."
        )
    else:
        challenger = best["name"] if best["name"] != "keep" and lead >= margin else None
        streak = streak_of(challenger)
        if challenger is not None and streak >= need:
            chosen = challenger
            rationale = (
                f"{chosen} beat keeping it as it is by {lead} (margin {margin}) for "
                f"{_wins(streak)} in a row."
            )
        else:
            chosen = "keep"
            if challenger is not None:
                rationale = (
                    f"Keep it as it is for now: {challenger} beat keeping it by {lead} "
                    f"(margin {margin}) for {_wins(streak)} in a row; it needs {need}."
                )
            else:
                runner = max(
                    (c for c in eligible if c["name"] != "keep"),
                    key=lambda c: (Decimal(c["score"]), -ORDER.index(c["name"])),
                    default=None,
                )
                rationale = "Keep it as it is: no candidate beat keeping it by the margin " + (
                    f"of {margin}."
                    if runner is None
                    else f"of {margin} (the best other was {runner['name']}, at {runner['score']})."
                )
    picked = by[chosen]
    expected = {
        "candidate": chosen,
        "budget_multiplier": picked["multiplier"],
        "per": "day",
        "within_days": WITHIN_DAYS,
        "spend_per_day_minor": picked["spend_per_day_minor"],
        "currency": inp.currency,
        "kpis": [
            {
                "objective_id": k["objective_id"],
                "kpi_key": k["kpi_key"],
                "expected": k["expected"],
                "change": k.get("change"),
            }
            for k in picked["kpis"]
        ],
    }
    kind: Kind = "hold" if chosen == "keep" else "change"
    reasons = [
        {"code": "not_scored", "message": f"{k['kpi_key']}: {k['reason']}"}
        for k in keep["kpis"]
        if k["status"] == "unavailable"
    ]
    return Scored(kind, candidates, chosen, challenger, streak, rationale, reasons, expected)


def replay(d: OptimizationDecision) -> Scored | None:
    """Score a stored decision again over its stored inputs (None: it scored nothing
    because the gate failed or nothing was weighted)."""
    if "totals" not in d.inputs:
        return None
    return score(Inputs.model_validate(d.inputs))


# Evaluating a campaign.


def gate_json(g: gates.GateResult) -> dict[str, Any]:
    return {
        "status": g.status,
        "passed": g.passed,
        "change": g.change,
        "traffic": g.traffic,
        "requirements": [r.as_json() for r in g.requirements],
        "missing": [r.as_json() for r in g.missing],
        "thresholds": g.thresholds.as_json(),
        "method": g.method,
        "data_realm": g.data_realm,
        "checked_at": g.checked_at.isoformat(),
    }


def _missing_words(g: gates.GateResult) -> str:
    parts = []
    for r in g.missing:
        if r.status == "unavailable":
            parts.append(f"{r.code}: {r.reason or 'not known'}")
        elif r.more_needed is not None and r.unit is not None:
            parts.append(f"{r.code}: {r.more_needed} more {r.unit} needed")
        else:
            parts.append(r.code)
    return "; ".join(p.rstrip(".") for p in parts)


async def _previous(session: AsyncSession, campaign_id: UUID) -> Previous | None:
    d = await session.scalar(
        select(OptimizationDecision)
        .where(OptimizationDecision.ad_campaign_id == campaign_id)
        .order_by(OptimizationDecision.evaluated_at.desc(), OptimizationDecision.id.desc())
        .limit(1)
    )
    return (
        None
        if d is None
        else Previous(decision_id=str(d.id), challenger=d.challenger, streak=d.streak)
    )


async def _objectives(
    session: AsyncSession, brand_id: UUID
) -> tuple[ObjectiveWeightSet | None, list[Objective]]:
    ws = await session.scalar(
        select(ObjectiveWeightSet).where(
            ObjectiveWeightSet.brand_id == brand_id, ObjectiveWeightSet.is_current
        )
    )
    if ws is None:
        return None, []
    rows = (
        await session.execute(
            select(ObjectiveWeight, BusinessObjective.name)
            .join(BusinessObjective, BusinessObjective.id == ObjectiveWeight.objective_id)
            .where(ObjectiveWeight.weight_set_id == ws.id, ObjectiveWeight.normalized_weight > 0)
            .order_by(ObjectiveWeight.objective_id)
        )
    ).all()
    targets = await targets_for(session, [w.objective_id for w, _ in rows])
    reg = registry()
    out = []
    for w, name in rows:
        goals = [
            Goal(
                kpi_key=t.kpi_key,
                kpi_version=t.kpi_version,
                floor=_text(t.floor_value),
                currency=t.currency,
            )
            for t in targets[w.objective_id]
            if reg.get(t.kpi_key, t.kpi_version) is not None
        ]
        out.append(
            Objective(
                objective_id=str(w.objective_id),
                name=name,
                weight=str(w.normalized_weight),
                goals=goals,
            )
        )
    return ws, out


async def _totals(
    session: AsyncSession, c: AdCampaign, now: datetime
) -> tuple[dict[str, Total], list[str]]:
    account = await session.get(IntegrationAccount, c.integration_account_id)
    if account is None or account.data_source_id is None or c.platform_ref is None:
        return {}, []
    yesterday = now.astimezone(ZoneInfo(c.time_zone)).date() - timedelta(days=1)
    found = await ad_numbers.campaign_totals(
        session,
        c.brand_id,
        data_source_id=account.data_source_id,
        campaign_ref=c.platform_ref,
        metric_keys=METRICS,
        first=c.first_day,
        last=min(yesterday, c.last_day),
    )
    totals = {
        k: Total(
            value=None if t.value is None else str(t.value),
            days_reported=t.days_reported,
            days=t.days,
            reason=t.reason,
        )
        for k, t in sorted(found.items())
        if t.value is not None
    }
    refs = sorted({f"observation:{i}" for t in found.values() for i in t.observation_ids})
    return totals, refs


async def evaluate(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    *,
    margin: Decimal,
    now: datetime | None = None,
) -> OptimizationDecision:
    """Evaluate one paid campaign and store the decision (proposed; audited)."""
    now = now or datetime.now(UTC)
    c = await session.scalar(
        select(AdCampaign)
        .where(AdCampaign.id == campaign_id, AdCampaign.brand_id == brand_id)
        .with_for_update()
    )
    if c is None:
        raise ProblemError(404, "not_found", "ad campaign not found")
    if c.status in NOT_RUNNING:
        raise ProblemError(
            409, "campaign_not_running", f"the campaign is {c.status}: there is nothing to tune"
        )
    gate = await gates.check_campaign(session, brand_id, c.id, "budget_change", now=now)
    model = Model(margin=str(margin))
    previous = await _previous(session, c.id)
    refs = [f"ad_campaign:{c.id}"]
    methods: dict[str, Any] = {"decision_score": METHOD, "sufficiency_gate": gate.method}
    base: dict[str, Any] = {
        "organization_id": ctx.org_id,
        "brand_id": brand_id,
        "ad_campaign_id": c.id,
        "status": "proposed",
        "gate": gate_json(gate),
        "data_realm": c.data_realm,
        "evaluated_at": now,
        "evaluated_by": ctx.user_id,
    }
    if not gate.passed:
        words = _missing_words(gate)
        d = OptimizationDecision(
            **base,
            kind="insufficient_data",
            candidates=[],
            chosen=None,
            challenger=None,
            streak=0,
            rationale=f"Not enough data to propose anything yet: {words}.",
            reasons=[{"code": "gate", "message": words}],
            data_refs=refs,
            weight_set_id=None,
            weights_version=None,
            method_versions=methods,
            inputs={
                "model": model.model_dump(mode="json"),
                "previous": None if previous is None else previous.model_dump(mode="json"),
            },
            expected_outcome=None,
        )
        return await _store(session, ctx, d)
    ws, objectives = await _objectives(session, brand_id)
    totals, observed = await _totals(session, c, now)
    if ws is None or not objectives:
        why = "The brand has no objective weights to score against."
        d = OptimizationDecision(
            **base,
            kind="insufficient_data",
            candidates=[],
            chosen=None,
            challenger=None,
            streak=0,
            rationale=f"Nothing to score yet: {why}",
            reasons=[{"code": "no_objective_weights", "message": why}],
            data_refs=refs + observed,
            weight_set_id=None if ws is None else ws.id,
            weights_version=None if ws is None else ws.version,
            method_versions=methods,
            inputs={
                "model": model.model_dump(mode="json"),
                "previous": None if previous is None else previous.model_dump(mode="json"),
            },
            expected_outcome=None,
        )
        return await _store(session, ctx, d)
    inputs = Inputs(
        currency=c.currency,
        totals=totals,
        objectives=objectives,
        weights_version=ws.version,
        ad_sets=0,
        previous=previous,
        model=model,
    )
    result = score(inputs)
    reg = registry()
    methods |= {
        "interval": stats.WILSON,
        "kpis": sorted(
            {
                f"{g.kpi_key}@{g.kpi_version}"
                for o in objectives
                for g in o.goals
                if reg.get(g.kpi_key, g.kpi_version) is not None
            }
        ),
    }
    d = OptimizationDecision(
        **base,
        kind=result.kind,
        candidates=result.candidates,
        chosen=result.chosen,
        challenger=result.challenger,
        streak=result.streak,
        rationale=result.rationale[:2000],
        reasons=result.reasons,
        data_refs=[*refs, f"objective_weight_set:{ws.id}", *observed],
        weight_set_id=ws.id,
        weights_version=ws.version,
        method_versions=methods,
        inputs=inputs.model_dump(mode="json"),
        expected_outcome=result.expected_outcome,
    )
    return await _store(session, ctx, d)


async def _store(
    session: AsyncSession, ctx: OrgContext, d: OptimizationDecision
) -> OptimizationDecision:
    session.add(d)
    await session.flush()
    await audit.record(
        session,
        ctx,
        PROPOSED,
        "optimization_decision",
        d.id,
        {
            "ad_campaign_id": str(d.ad_campaign_id),
            "kind": d.kind,
            "chosen": d.chosen,
            "challenger": d.challenger,
            "streak": d.streak,
            "weights_version": d.weights_version,
            "method": METHOD,
        },
    )
    return d


async def list_decisions(
    session: AsyncSession, brand_id: UUID, campaign_id: UUID | None = None, limit: int = 50
) -> list[OptimizationDecision]:
    q = select(OptimizationDecision).where(OptimizationDecision.brand_id == brand_id)
    if campaign_id is not None:
        q = q.where(OptimizationDecision.ad_campaign_id == campaign_id)
    q = q.order_by(OptimizationDecision.evaluated_at.desc(), OptimizationDecision.id.desc())
    return list(await session.scalars(q.limit(limit)))


async def get_decision(
    session: AsyncSession, brand_id: UUID, decision_id: UUID
) -> OptimizationDecision:
    d = await session.get(OptimizationDecision, decision_id)
    if d is None or d.brand_id != brand_id:
        raise ProblemError(404, "not_found", "optimization decision not found")
    return d
