"""Objective weight normalization (PRD §15, reference mock: 5/5/100/100/70 = 280%).

Sliders record *raw importance* (0-100). Stored weights are always normalized so they
sum to exactly 1: ``w_i = raw_i / sum(raw)``. For display, percentages are rounded with
the largest-remainder method so the shown values also add up to exactly 100.0.
"""

from collections.abc import Hashable
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal

WEIGHT_PLACES = Decimal("0.00000001")


class WeightError(ValueError):
    pass


def normalize[K: Hashable](raw: dict[K, int]) -> dict[K, Decimal]:
    """Also used for the opportunity factor weights (mos.opportunities), keyed by name."""
    if not raw:
        raise WeightError("at least one objective is required")
    if any(v < 0 or v > 100 for v in raw.values()):
        raise WeightError("raw weights must be between 0 and 100")
    total = sum(raw.values())
    if total == 0:
        raise WeightError("at least one objective needs a weight above zero")
    keys = sorted(raw, key=str)
    weights = {k: (Decimal(raw[k]) / total).quantize(WEIGHT_PLACES, ROUND_HALF_EVEN) for k in keys}
    # Put any rounding residue on the largest weight so the stored sum is exactly 1.
    residue = Decimal(1) - sum(weights.values())
    if residue:
        biggest = max(keys, key=lambda k: (raw[k], str(k)))
        weights[biggest] += residue
    return weights


def display_percentages[K: Hashable](
    weights: dict[K, Decimal], places: int = 1
) -> dict[K, Decimal]:
    """Largest-remainder rounding: shown percentages always total exactly 100."""
    unit = Decimal(1).scaleb(-places)
    exact = {k: w * 100 for k, w in weights.items()}
    floored = {k: v.quantize(unit, ROUND_DOWN) for k, v in exact.items()}
    missing = int(((Decimal(100) - sum(floored.values())) / unit).to_integral_value())
    for k in sorted(exact, key=lambda k: (exact[k] - floored[k], str(k)), reverse=True)[:missing]:
        floored[k] += unit
    return floored
