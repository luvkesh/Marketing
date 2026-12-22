"""An experiment's design as pure code: how its KPI is compared, the sample each arm needs,
its interim boundaries, and the hash that locks it at start (backlog 8.1.2).

No database and no model: the same design always gives the same numbers and hash. The
statistics are ``mos.measurement.stats`` (8.1.1); nothing here re-derives them.

- A KPI whose formula is ``successes / trials * 100`` over two counts, in percent (CTR,
  engagement rate, conversion rate, ...), is compared as two proportions: the baseline is
  the control's expected rate in percent and the effect is absolute, in percentage points,
  in the KPI's better direction. One unit of sample is one of the trials (an impression,
  a session, ...).
- Any other KPI is compared as two means, one observation per post: it needs the
  baseline's standard deviation per post, and the effect is absolute, in the KPI's unit.
- With more than two arms every arm is compared with the control, and the sample size is
  computed at ``alpha / comparisons`` (Bonferroni, which the analysis's Holm adjustment
  never needs more than).
- The stopping rule is a fixed horizon (one look at the full sample) or O'Brien-Fleming
  looks (2 to 10, equally spaced): their boundaries at ``alpha / comparisons``, two-sided,
  are stored with the design. The planned sample is the fixed-horizon one; the small
  increase a group sequential design needs for the same power is not added.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from mos.measurement import stats
from mos.measurement.registry import KpiDefinition

Test = Literal["two_proportions", "two_means"]
StoppingRule = Literal["fixed_horizon", "obrien_fleming"]
DESIGN_HASH = "experiment_design@1"
_SHARE = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*/\s*([a-z][a-z0-9_]*)\s*\*\s*100\s*$")
_HUNDRED = Decimal(100)


class DesignError(ValueError):
    """A design the statistics cannot plan: ``code`` and the reason, for a 422."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Comparison:
    test: Test
    sample_unit: str
    # For a share: the formula's numerator and denominator inputs.
    successes: str | None = None
    trials: str | None = None


def comparison_of(kpi: KpiDefinition) -> Comparison:
    """How the KPI's arms are compared (see the module docstring)."""
    m = _SHARE.match(kpi.formula)
    if (
        m is not None
        and kpi.unit == "percent"
        and kpi.inputs.get(m.group(1)) == "count"
        and kpi.inputs.get(m.group(2)) == "count"
        and m.group(1) != m.group(2)
    ):
        return Comparison("two_proportions", m.group(2), m.group(1), m.group(2))
    return Comparison("two_means", "post")


@dataclass(frozen=True)
class Inputs:
    baseline: Decimal
    baseline_sd: Decimal | None
    minimum_detectable_effect: Decimal
    alpha: Decimal
    power: Decimal
    arms: int
    stopping_rule: StoppingRule
    interim_looks: int | None


@dataclass(frozen=True)
class Plan:
    comparison: Comparison
    comparisons: int
    alpha_per_comparison: float
    required_per_arm: int
    exact_per_arm: float
    method: str
    boundaries: dict[str, Any] | None


def plan(kpi: KpiDefinition, inputs: Inputs) -> Plan:
    """The sample each arm needs and the interim boundaries, or ``DesignError``."""
    comparison = comparison_of(kpi)
    if inputs.minimum_detectable_effect <= 0:
        raise DesignError("validation_failed", "the smallest change worth finding must be above 0")
    if not (Decimal(0) < inputs.alpha < Decimal("0.5")):
        raise DesignError(
            "validation_failed", "the chance of a false winner must be above 0 and below 0.5"
        )
    if not (Decimal("0.5") <= inputs.power < Decimal(1)):
        raise DesignError(
            "validation_failed", "the chance to find a real change must be at least 0.5 and below 1"
        )
    comparisons = max(1, inputs.arms - 1)
    alpha = float(inputs.alpha) / comparisons
    better = 1 if kpi.direction == "higher_is_better" else -1
    try:
        if comparison.test == "two_proportions":
            if inputs.baseline_sd is not None:
                raise DesignError(
                    "validation_failed", f"{kpi.key} is a share: it takes no baseline_sd"
                )
            rate_a = inputs.baseline / _HUNDRED
            rate_b = rate_a + better * inputs.minimum_detectable_effect / _HUNDRED
            if not (Decimal(0) < rate_a < Decimal(1)) or not (Decimal(0) < rate_b < Decimal(1)):
                raise DesignError(
                    "effect_out_of_range",
                    "the rate now, and the rate after the smallest change worth finding,"
                    " must both be above 0 and below 100 in 100",
                )
            size = stats.sample_size_two_proportions(
                rate_a, rate_b, alpha=alpha, power=inputs.power
            )
        else:
            if inputs.baseline_sd is None:
                raise DesignError(
                    "baseline_sd_required",
                    f"{kpi.key} is compared as a mean per post: give its standard deviation",
                )
            size = stats.sample_size_two_means(
                inputs.minimum_detectable_effect,
                inputs.baseline_sd,
                alpha=alpha,
                power=inputs.power,
            )
    except ValueError as exc:
        if isinstance(exc, DesignError):
            raise
        raise DesignError("validation_failed", str(exc)) from None
    boundaries = None
    if inputs.stopping_rule == "obrien_fleming":
        if inputs.interim_looks is None or not 2 <= inputs.interim_looks <= 10:
            raise DesignError("validation_failed", "O'Brien-Fleming needs 2 to 10 looks")
        spending = stats.obrien_fleming_spending(inputs.interim_looks, alpha=alpha)
        boundaries = {
            "method": spending.method,
            "alpha": spending.alpha,
            "looks": [
                {
                    "information": look.information,
                    "cumulative_alpha": look.cumulative_alpha,
                    "alpha_spent": look.alpha_spent,
                    "z_boundary": look.z_boundary,
                    "nominal_p": look.nominal_p,
                }
                for look in spending.looks
            ],
        }
    elif inputs.interim_looks is not None:
        raise DesignError("validation_failed", "a fixed horizon has no interim looks")
    return Plan(
        comparison, comparisons, alpha, size.per_arm, size.exact_per_arm, size.method, boundaries
    )


@dataclass(frozen=True)
class ArmDesign:
    position: int
    name: str
    is_control: bool
    adaptation_id: UUID | None


def design_hash(fields: dict[str, Any], arms: Sequence[ArmDesign]) -> str:
    """SHA-256 of the design (``fields``: every design column) and its arms, canonical JSON.
    The analysis recomputes it from the stored rows to show the design did not change."""
    body = {
        "method": DESIGN_HASH,
        "fields": {k: _canonical(v) for k, v in sorted(fields.items())},
        "arms": [
            {
                "position": a.position,
                "name": a.name,
                "is_control": a.is_control,
                "adaptation_id": None if a.adaptation_id is None else str(a.adaptation_id),
            }
            for a in sorted(arms, key=lambda a: a.position)
        ],
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _canonical(value: Any) -> Any:
    if isinstance(value, Decimal):
        # 5, 5.0 and 5.000000 are one value: the hash must not change with storage scale.
        normal = value.normalize()
        return format(normal, "f")
    if isinstance(value, dict | list | str | int | bool) or value is None:
        return value
    return str(value)
