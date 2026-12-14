"""Opportunity scoring, methodology ``opportunity-score@1`` (backlog 3.3.1; PRD RES-02).

A score ranks content opportunities against each other for planning. It is prioritization,
not prediction: it says which ideas best match what the brand has said matters, given the
evidence and assessments on record, and nothing about the results an idea will get.

Six factors, each a value from 0 to 1 or ``unavailable`` with a reason (a missing factor is
never 0, CLAUDE.md constraint 6):

- objective alignment: the sum of the current normalized weights of the active objectives
  the opportunity is linked to (``mos.objectives``). Unavailable when it is linked to none,
  or the brand has no objective weights.
- audience fit: a person's rating, 1 (poor) to 5 (strong), of the fit with the linked
  audience segments: (rating - 1) / 4.
- evidence strength: the best evidence grade among its active linked research findings:
  A 1, B 0.75, C 0.5, D 0.25.
- demand signal: search demand from Search Console queries. This version has no per-query
  data (task 3.1.6), so the factor is always unavailable; the version that measures it will
  be ``opportunity-score@2``.
- effort: a person's estimate, 1 (little) to 5 (a lot): (5 - effort) / 4.
- risk: a person's assessment, 1 (low) to 5 (high): (5 - risk) / 4.

The brand weighs the factors (raw importance 0 to 100, stored normalized to sum to 1, in
versions, like objective weights). Coverage is the total weight of the factors that are
available. The score is the weighted mean of the available factors, in points from 0 to
100: sum(weight x value) / coverage x 100. Below 50% coverage there is too little to rank
on, and the score is unavailable (``low_coverage``). Each factor's contribution is its share
of the score in points.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal
from uuid import UUID

from mos.objectives.weights import normalize

METHODOLOGY: Final = "opportunity-score@1"
LABEL: Final = "Prioritization, not prediction"
MIN_COVERAGE: Final = Decimal("0.5")
SCORE_PLACES: Final = Decimal("0.1")
CONTRIBUTION_PLACES: Final = Decimal("0.01")
COVERAGE_PLACES: Final = Decimal("0.0001")
GRADE_VALUE: Final[dict[str, Decimal]] = {
    "A": Decimal(1),
    "B": Decimal("0.75"),
    "C": Decimal("0.5"),
    "D": Decimal("0.25"),
}

Status = Literal["ok", "unavailable"]


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    definition: str
    default_weight: int


FACTORS: Final[tuple[Factor, ...]] = (
    Factor(
        "objective_alignment",
        "Objective alignment",
        "The sum of the current weights of the active objectives it serves.",
        30,
    ),
    Factor(
        "audience_fit",
        "Audience fit",
        "A person's rating from 1 (poor) to 5 (strong) of the fit with its audience segments.",
        15,
    ),
    Factor(
        "evidence_strength",
        "Evidence strength",
        "The best grade among its active research findings: A 1, B 0.75, C 0.5, D 0.25.",
        20,
    ),
    Factor(
        "demand_signal",
        "Demand signal",
        "Search demand from Search Console queries. Not measured yet (per-query data comes "
        "later), so it is always unavailable.",
        15,
    ),
    Factor("effort", "Effort", "A person's estimate from 1 (little) to 5 (a lot).", 10),
    Factor("risk", "Risk", "A person's assessment from 1 (low) to 5 (high).", 10),
)
FACTOR_KEYS: Final[tuple[str, ...]] = tuple(f.key for f in FACTORS)
DEFAULT_RAW: Final[dict[str, int]] = {f.key: f.default_weight for f in FACTORS}


def default_weights() -> dict[str, Decimal]:
    return normalize(dict(DEFAULT_RAW))


@dataclass(frozen=True)
class Inputs:
    """What one opportunity is scored on, read by ``mos.opportunities.service``."""

    # The current normalized weight of each active objective; None: the brand has none.
    objective_weights: Mapping[UUID, Decimal] | None
    objective_ids: Sequence[UUID]
    audience_fit: int | None
    # Grades of the linked findings that are still active.
    finding_grades: Sequence[str]
    effort: int | None
    risk: int | None


@dataclass(frozen=True)
class FactorResult:
    key: str
    status: Status
    value: Decimal | None
    reason: str | None = None
    basis: dict[str, Any] = field(default_factory=dict)


def _ok(key: str, value: Decimal, **basis: Any) -> FactorResult:
    return FactorResult(key, "ok", value, None, basis)


def _missing(key: str, reason: str) -> FactorResult:
    return FactorResult(key, "unavailable", None, reason)


def _scale(rating: int, *, higher_is_better: bool) -> Decimal:
    if not 1 <= rating <= 5:
        raise ValueError("ratings are from 1 to 5")
    return Decimal(rating - 1 if higher_is_better else 5 - rating) / 4


def factors(inputs: Inputs) -> list[FactorResult]:
    out: list[FactorResult] = []
    if not inputs.objective_ids:
        out.append(_missing("objective_alignment", "no_objective_linked"))
    elif inputs.objective_weights is None:
        out.append(_missing("objective_alignment", "objective_weights_not_set"))
    else:
        served = [i for i in inputs.objective_ids if i in inputs.objective_weights]
        total = sum((inputs.objective_weights[i] for i in served), Decimal(0))
        out.append(
            _ok(
                "objective_alignment",
                min(total, Decimal(1)),
                objectives_linked=len(inputs.objective_ids),
                active_weighted=len(served),
            )
        )
    if inputs.audience_fit is None:
        out.append(_missing("audience_fit", "not_rated"))
    else:
        rating = inputs.audience_fit
        out.append(_ok("audience_fit", _scale(rating, higher_is_better=True), rating=rating))
    if not inputs.finding_grades:
        out.append(_missing("evidence_strength", "no_active_finding"))
    else:
        best = min(inputs.finding_grades)  # "A" < "B" < "C" < "D"
        out.append(
            _ok(
                "evidence_strength",
                GRADE_VALUE[best],
                best_grade=best,
                active_findings=len(inputs.finding_grades),
            )
        )
    out.append(_missing("demand_signal", "no_search_demand_data"))
    if inputs.effort is None:
        out.append(_missing("effort", "not_estimated"))
    else:
        out.append(
            _ok("effort", _scale(inputs.effort, higher_is_better=False), estimate=inputs.effort)
        )
    if inputs.risk is None:
        out.append(_missing("risk", "not_assessed"))
    else:
        out.append(_ok("risk", _scale(inputs.risk, higher_is_better=False), assessment=inputs.risk))
    return out


@dataclass(frozen=True)
class Score:
    status: Status
    value: Decimal | None
    reason: str | None
    coverage: Decimal
    breakdown: list[dict[str, Any]]
    methodology: str = METHODOLOGY


def score(inputs: Inputs, weights: Mapping[str, Decimal]) -> Score:
    """Scores one opportunity with normalized factor weights (summing to 1)."""
    if set(weights) != set(FACTOR_KEYS):
        raise ValueError("weights must name every factor")
    results = factors(inputs)
    coverage = sum((weights[r.key] for r in results if r.status == "ok"), Decimal(0))
    weighted = sum((weights[r.key] * r.value for r in results if r.value is not None), Decimal(0))
    scored = coverage >= MIN_COVERAGE and coverage > 0
    breakdown = []
    for r in results:
        contribution = None
        if scored and r.value is not None:
            share = weights[r.key] * r.value / coverage * 100
            contribution = str(share.quantize(CONTRIBUTION_PLACES, ROUND_HALF_EVEN))
        breakdown.append(
            {
                "factor": r.key,
                "status": r.status,
                "value": None if r.value is None else str(r.value),
                "weight": str(weights[r.key]),
                "contribution": contribution,
                "reason": r.reason,
                "basis": r.basis,
            }
        )
    shown_coverage = coverage.quantize(COVERAGE_PLACES, ROUND_HALF_EVEN)
    if not scored:
        return Score("unavailable", None, "low_coverage", shown_coverage, breakdown)
    value = (weighted / coverage * 100).quantize(SCORE_PLACES, ROUND_HALF_EVEN)
    return Score("ok", value, None, shown_coverage, breakdown)
