"""Mann-Kendall and Theil-Sen (``fatigue@1``, backlog 8.3.2) against hand-worked examples."""

from decimal import Decimal

import pytest

from mos.measurement.trend_test import mann_kendall, theil_sen


def d(*values: float | int | str) -> list[Decimal]:
    return [Decimal(str(v)) for v in values]


def test_a_rising_series_of_seven() -> None:
    # S = 21 pairs all rising; Var S = 7*6*19/18 = 44.3333; Z = (21 - 1) / 6.6583 = 3.0038.
    mk = mann_kendall(d(1, 2, 3, 4, 5, 6, 7))
    assert (mk.n, mk.s, mk.direction) == (7, 21, 1)
    assert mk.variance.quantize(Decimal("0.0001")) == Decimal("44.3333")
    assert mk.z == Decimal("3.0038")
    assert mk.p_value == Decimal("0.002667")


def test_ties_shrink_the_variance() -> None:
    # [1, 2, 2, 3]: S = 5 (the tied pair counts 0); Var = (4*3*13 - 2*1*9) / 18 = 7.6667.
    mk = mann_kendall(d(1, 2, 2, 3))
    assert mk.s == 5
    assert mk.variance.quantize(Decimal("0.0001")) == Decimal("7.6667")
    assert mk.z == Decimal("1.4446")
    assert mk.p_value == Decimal("0.148562")


def test_falling_and_flat() -> None:
    falling = mann_kendall(d(5, 4, 3, 2, 1))
    assert (falling.s, falling.direction) == (-10, -1)
    assert falling.z < 0
    flat = mann_kendall(d(2, 2, 2, 2))
    assert (flat.s, flat.variance, flat.p_value) == (0, Decimal(0), Decimal(1))


def test_too_short_raises() -> None:
    with pytest.raises(ValueError, match="at least 3"):
        mann_kendall(d(1, 2))


def test_theil_sen_is_the_median_pairwise_slope() -> None:
    # Pairwise slopes of (0,1) (1,2) (2,4) (3,4) (4,5): 1, 1.5, 1, 1, 2, 1, 1, 0, 0.5, 1;
    # median 1. Intercept: median of y - x = 1, 1, 2, 1, 1 -> 1.
    fit = theil_sen([0, 1, 2, 3, 4], d(1, 2, 4, 4, 5))
    assert (fit.slope, fit.intercept) == (Decimal(1), Decimal(1))
    assert fit.at(10) == Decimal(11)
    # An outlier barely moves it.
    robust = theil_sen([0, 1, 2, 3, 4], d(1, 2, 3, 4, 100))
    assert robust.slope == Decimal(1)


def test_theil_sen_needs_two_x_values() -> None:
    with pytest.raises(ValueError, match="two different"):
        theil_sen([1, 1], d(1, 2))
    with pytest.raises(ValueError, match="differ in length"):
        theil_sen([1, 2], d(1))
