"""opportunity-score@2 (backlog 3.3.1): factors from 0 to 1 or unavailable (never 0 for
missing), a weighted mean over the available factors, coverage over the weight this version
can measure, and no score below 50%."""

from decimal import Decimal
from uuid import uuid4

import pytest

from mos.objectives.weights import normalize
from mos.opportunities import scoring
from mos.opportunities.scoring import Inputs

A, B, C = uuid4(), uuid4(), uuid4()


def inputs(**overrides: object) -> Inputs:
    base: dict[str, object] = {
        "objective_weights": {A: Decimal("0.6"), B: Decimal("0.4")},
        "objective_ids": [A],
        "audience_fit": 4,
        "finding_grades": ["B", "C"],
        "effort": 2,
        "risk": 1,
    }
    base.update(overrides)
    return Inputs(**base)  # type: ignore[arg-type]


def by_factor(result: scoring.Score) -> dict[str, dict[str, object]]:
    return {b["factor"]: b for b in result.breakdown}


def test_default_weights_sum_to_one_in_factor_order() -> None:
    weights = scoring.default_weights()
    assert sum(weights.values()) == 1
    assert weights == {
        "objective_alignment": Decimal("0.3"),
        "audience_fit": Decimal("0.15"),
        "evidence_strength": Decimal("0.2"),
        "demand_signal": Decimal("0.15"),
        "effort": Decimal("0.1"),
        "risk": Decimal("0.1"),
    }


def test_a_full_score_is_the_weighted_mean_of_the_available_factors() -> None:
    result = scoring.score(inputs(), scoring.default_weights())
    # 0.3x0.6 + 0.15x0.75 + 0.2x0.75 + 0.1x0.75 + 0.1x1 = 0.6175 over a known weight of
    # 0.85. Every factor this version can measure is known: coverage is 100%, the
    # never-measured demand signal's 15% is not held against it (bug sweep T1-13).
    assert (result.status, result.value, result.coverage) == (
        "ok",
        Decimal("72.6"),
        Decimal("1"),
    )
    assert result.methodology == "opportunity-score@2"
    factors = by_factor(result)
    assert {k: f["value"] for k, f in factors.items()} == {
        "objective_alignment": "0.6",
        "audience_fit": "0.75",
        "evidence_strength": "0.75",
        "demand_signal": None,
        "effort": "0.75",
        "risk": "1",
    }
    assert {k: f["contribution"] for k, f in factors.items()} == {
        "objective_alignment": "21.18",
        "audience_fit": "13.24",
        "evidence_strength": "17.65",
        "demand_signal": None,
        "effort": "8.82",
        "risk": "11.76",
    }
    assert factors["evidence_strength"]["basis"] == {"best_grade": "B", "active_findings": 2}
    assert factors["demand_signal"]["reason"] == "no_search_demand_data"


def test_a_missing_factor_is_unavailable_never_zero() -> None:
    result = scoring.score(
        inputs(objective_ids=[], audience_fit=None, finding_grades=[]), scoring.default_weights()
    )
    factors = by_factor(result)
    for key, reason in [
        ("objective_alignment", "no_objective_linked"),
        ("audience_fit", "not_rated"),
        ("evidence_strength", "no_active_finding"),
    ]:
        assert (factors[key]["status"], factors[key]["value"], factors[key]["reason"]) == (
            "unavailable",
            None,
            reason,
        )
    # Effort and risk alone hold 20 of the 85% that can be measured: too little to rank on.
    assert (result.status, result.value, result.reason) == ("unavailable", None, "low_coverage")
    assert result.coverage == Decimal("0.2353")
    assert all(f["contribution"] is None for f in result.breakdown)


def test_objective_alignment_needs_weights_and_counts_only_active_objectives() -> None:
    weights = scoring.default_weights()
    unset = by_factor(scoring.score(inputs(objective_weights=None), weights))
    assert unset["objective_alignment"]["reason"] == "objective_weights_not_set"
    # Linked only to an objective that is paused (no current weight): it serves nothing.
    paused = by_factor(scoring.score(inputs(objective_ids=[C]), weights))["objective_alignment"]
    assert (paused["status"], paused["value"]) == ("ok", "0")
    assert paused["basis"] == {"objectives_linked": 1, "active_weighted": 0}
    both = by_factor(scoring.score(inputs(objective_ids=[A, B]), weights))["objective_alignment"]
    assert both["value"] == "1.0"


def test_ratings_map_to_values_and_are_bounded() -> None:
    weights = scoring.default_weights()
    best = by_factor(scoring.score(inputs(audience_fit=5, effort=1, risk=1), weights))
    worst = by_factor(scoring.score(inputs(audience_fit=1, effort=5, risk=5), weights))
    assert [best[k]["value"] for k in ("audience_fit", "effort", "risk")] == ["1", "1", "1"]
    assert [worst[k]["value"] for k in ("audience_fit", "effort", "risk")] == ["0", "0", "0"]
    with pytest.raises(ValueError, match="1 to 5"):
        scoring.score(inputs(effort=6), weights)


@pytest.mark.parametrize(
    ("grade", "value"), [("A", "1"), ("B", "0.75"), ("C", "0.5"), ("D", "0.25")]
)
def test_evidence_is_the_best_active_grade(grade: str, value: str) -> None:
    result = scoring.score(inputs(finding_grades=[grade, "D"]), scoring.default_weights())
    assert by_factor(result)["evidence_strength"]["value"] == value


def test_weights_change_the_score_and_must_name_every_factor() -> None:
    only_alignment = {k: Decimal(0) for k in scoring.FACTOR_KEYS} | {
        "objective_alignment": Decimal(1)
    }
    result = scoring.score(inputs(), only_alignment)
    # Every other available factor weighs nothing: the score is the alignment alone.
    assert (result.value, result.coverage) == (Decimal("60.0"), Decimal("1.0"))
    no_weight_left = {k: Decimal(0) for k in scoring.FACTOR_KEYS} | {"demand_signal": Decimal(1)}
    assert scoring.score(inputs(), no_weight_left).reason == "low_coverage"
    with pytest.raises(ValueError, match="every factor"):
        scoring.score(inputs(), {"effort": Decimal(1)})


def test_the_never_measured_factor_does_not_count_against_coverage() -> None:
    """Bug sweep (T1-13): goals and the customer fit (45 of the 85% that can be measured)
    are enough to score; under @1 they were 45% of all the weight, no score, and a brand that
    gave the demand signal more weight could never reach 50%."""
    weights = scoring.default_weights()
    result = scoring.score(inputs(finding_grades=[], effort=None, risk=None), weights)
    assert (result.status, result.coverage) == ("ok", Decimal("0.5294"))
    heavy_demand = normalize(
        {"objective_alignment": 10, "audience_fit": 10, "evidence_strength": 10,
         "demand_signal": 60, "effort": 5, "risk": 5}
    )  # fmt: skip
    full = scoring.score(inputs(), heavy_demand)
    assert (full.status, full.coverage) == ("ok", Decimal("1"))
