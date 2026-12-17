"""Monotonic trend over a short daily series: Mann-Kendall test and Theil-Sen slope.

Deterministic, distribution-free methods used by ``fatigue@1`` (backlog 8.3.2); the P8
ground rules say statistics are code, never a model.

- Mann-Kendall (Mann 1945, Kendall 1975): ``S`` is the sum of ``sign(x_j - x_i)`` over all
  pairs ``i < j``; under no trend its variance is
  ``(n(n-1)(2n+5) - sum t(t-1)(2t+5)) / 18`` where ``t`` runs over the sizes of groups of
  tied values. The normal approximation with continuity correction gives
  ``Z = (S - sign(S)) / sqrt(Var S)`` and the two-sided p-value ``2 (1 - Phi(|Z|))``
  (Gilbert 1987, section 16.4).
- Theil-Sen (Theil 1950, Sen 1968): the slope is the median of the pairwise slopes
  ``(y_j - y_i) / (x_j - x_i)`` over pairs with ``x_i != x_j``; the intercept is the median of
  ``y_i - slope * x_i`` (Conover's choice). Exact on ``Decimal``.

The inputs are present values only: a missing day is left out by the caller, never zero.
"""

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from mos.measurement.robust_z import median
from mos.measurement.stats import normal_sf

MIN_POINTS: Final = 3
_P_PLACES: Final = Decimal("0.000001")


@dataclass(frozen=True)
class MannKendall:
    n: int
    s: int
    variance: Decimal
    z: Decimal
    p_value: Decimal

    @property
    def direction(self) -> int:
        return (self.s > 0) - (self.s < 0)


@dataclass(frozen=True)
class TheilSen:
    slope: Decimal
    intercept: Decimal

    def at(self, x: Decimal | int) -> Decimal:
        return self.intercept + self.slope * Decimal(x)


def mann_kendall(values: Sequence[Decimal]) -> MannKendall:
    """The test over ``values`` in time order. Fewer than 3 values raise."""
    n = len(values)
    if n < MIN_POINTS:
        raise ValueError(f"a trend test needs at least {MIN_POINTS} values, got {n}")
    s = 0
    for i in range(n - 1):
        for j in range(i + 1, n):
            d = values[j] - values[i]
            s += (d > 0) - (d < 0)
    ties = sum(t * (t - 1) * (2 * t + 5) for t in Counter(values).values() if t > 1)
    variance = Decimal(n * (n - 1) * (2 * n + 5) - ties) / 18
    if variance == 0:
        return MannKendall(n, s, variance, Decimal(0), Decimal(1))
    corrected = s - (s > 0) + (s < 0)
    z = Decimal(corrected) / variance.sqrt()
    p = Decimal(repr(2 * normal_sf(math.fabs(float(z)))))
    return MannKendall(
        n, s, variance, z.quantize(Decimal("0.0001")), min(p, Decimal(1)).quantize(_P_PLACES)
    )


def theil_sen(xs: Sequence[int], ys: Sequence[Decimal]) -> TheilSen:
    """The median slope of ``ys`` against ``xs`` (e.g. day numbers)."""
    if len(xs) != len(ys):
        raise ValueError("xs and ys differ in length")
    slopes = [
        (ys[j] - ys[i]) / Decimal(xs[j] - xs[i])
        for i in range(len(xs) - 1)
        for j in range(i + 1, len(xs))
        if xs[j] != xs[i]
    ]
    if not slopes:
        raise ValueError("a slope needs two different x values")
    slope = median(slopes)
    intercept = median([y - slope * Decimal(x) for x, y in zip(xs, ys, strict=True)])
    return TheilSen(slope, intercept)
