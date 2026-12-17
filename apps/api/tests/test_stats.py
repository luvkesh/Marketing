"""mos.measurement.stats against published worked examples (backlog 8.1.1).

Each example test names its source. Where a source prints fewer than four decimals, the
four-decimal value was cross-checked against SciPy 1.18 or statsmodels 0.15 (computed once,
outside the repository; neither is a dependency) and the test says so.
"""

import itertools
import math
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mos.measurement import stats


def r4(x: float) -> float:
    return round(x, 4)


# --- special functions --------------------------------------------------------------------


def test_special_functions_match_tables() -> None:
    """Abramowitz and Stegun, tables 26.1 (normal) and 26.10 (t); I_x checked with SciPy."""
    assert r4(stats.normal_ppf(0.975)) == 1.9600
    assert r4(stats.normal_ppf(0.8)) == 0.8416
    assert r4(stats.normal_cdf(1.0)) == 0.8413
    assert r4(stats.student_t_ppf(0.975, 10)) == 2.2281
    assert r4(stats.student_t_sf(2.0, 3.5)) == 0.0631  # SciPy t.sf(2, 3.5) = 0.063069
    assert r4(stats.regularized_incomplete_beta(2.5, 7.25, 0.3)) == 0.6605  # beta.cdf
    assert stats.normal_ppf(1e-10) == pytest.approx(-6.361340902404, abs=1e-9)


# --- sample size --------------------------------------------------------------------------


def test_sample_size_two_proportions_10_vs_15_percent() -> None:
    """Fleiss, Levin and Paik (2003) eq. 4.14; 10% vs 15%, alpha 0.05, power 0.8 gives 686
    per group, as in the ClinCalc and Sealed Envelope calculators. 685.5969 by SciPy."""
    result = stats.sample_size_two_proportions(Decimal("0.10"), Decimal("0.15"))
    assert result.per_arm == 686
    assert r4(result.exact_per_arm) == 685.5969
    assert result.method == "sample_size_two_proportions@1"


def test_sample_size_two_means_half_sd() -> None:
    """Normal approximation for an effect of half a standard deviation, alpha 0.05, power
    0.8: 2 (1.95996 + 0.84162)^2 / 0.25 = 62.79, so 63 per group (e.g. Chow, Shao and Wang,
    sec. 3.2; Cohen's 64 adds the t correction)."""
    result = stats.sample_size_two_means(5, 10)
    assert result.per_arm == 63
    assert r4(result.exact_per_arm) == 62.7910
    assert result.method == "sample_size_two_means@1"


@settings(max_examples=200, deadline=None)
@given(
    base=st.floats(min_value=0.01, max_value=0.9),
    small=st.floats(min_value=0.001, max_value=0.04),
    extra=st.floats(min_value=0.001, max_value=0.05),
    power=st.floats(min_value=0.5, max_value=0.99),
)
def test_sample_size_shrinks_as_the_effect_grows(
    base: float, small: float, extra: float, power: float
) -> None:
    near = stats.sample_size_two_proportions(base, base + small, power=power)
    far = stats.sample_size_two_proportions(base, base + small + extra, power=power)
    assert far.exact_per_arm < near.exact_per_arm
    assert far.per_arm <= near.per_arm
    m_near = stats.sample_size_two_means(small, 1, power=power)
    m_far = stats.sample_size_two_means(small + extra, 1, power=power)
    assert m_far.exact_per_arm < m_near.exact_per_arm


# --- Wilson and Newcombe ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("successes", "trials", "lower", "upper"),
    [
        (81, 263, 0.2553, 0.3662),
        (15, 148, 0.0624, 0.1605),
        (0, 20, 0.0, 0.1611),
        (1, 29, 0.0061, 0.1718),
    ],
)
def test_wilson_newcombe_1998_single_proportion(
    successes: int, trials: int, lower: float, upper: float
) -> None:
    """Newcombe, Stat Med 17:857-872 (1998), table II, method 3 (Wilson score)."""
    interval = stats.wilson_interval(successes, trials)
    assert (r4(interval.lower), r4(interval.upper)) == (lower, upper)
    assert interval.method == "wilson@1"


@pytest.mark.parametrize(
    ("a", "b", "lower", "upper"),
    [
        ((48, 80), (56, 70), 0.0524, 0.3339),
        ((3, 10), (9, 10), 0.1705, 0.8090),
        ((0, 29), (5, 56), -0.0381, 0.1926),
    ],
)
def test_newcombe_1998_difference(
    a: tuple[int, int], b: tuple[int, int], lower: float, upper: float
) -> None:
    """Newcombe, Stat Med 17:873-890 (1998), table II, method 10 (hybrid score, no
    continuity correction); also statsmodels confint_proportions_2indep(method='newcomb')."""
    result = stats.two_proportion_test(a[0], a[1], b[0], b[1])
    assert (r4(result.difference.lower), r4(result.difference.upper)) == (lower, upper)


def test_two_proportion_z_test() -> None:
    """Pooled z test on Newcombe's 56/70 vs 48/80 example: z 2.6502, p 0.0080, the same as
    statsmodels proportions_ztest (z 2.650172, p 0.008045)."""
    result = stats.two_proportion_test(48, 80, 56, 70)
    assert r4(result.z) == 2.6502
    assert r4(result.p_value) == 0.0080
    assert result.significant
    assert r4(result.difference.estimate) == 0.2000
    assert result.method == "two_proportion@1"
    assert r4(stats.two_proportion_test(56, 70, 48, 80).z) == -2.6502


@settings(max_examples=200, deadline=None)
@given(
    n1=st.integers(min_value=1, max_value=5000),
    n2=st.integers(min_value=1, max_value=5000),
    f1=st.floats(min_value=0, max_value=1),
    f2=st.floats(min_value=0, max_value=1),
    alpha=st.floats(min_value=0.001, max_value=0.5),
)
def test_intervals_contain_the_estimate(
    n1: int, n2: int, f1: float, f2: float, alpha: float
) -> None:
    s1, s2 = round(f1 * n1), round(f2 * n2)
    for s, n in ((s1, n1), (s2, n2)):
        w = stats.wilson_interval(s, n, confidence=1 - alpha)
        assert 0.0 <= w.lower <= w.estimate <= w.upper <= 1.0
    if s1 + s2 in (0, n1 + n2):
        with pytest.raises(ValueError, match="same outcome"):
            stats.two_proportion_test(s1, n1, s2, n2, alpha=alpha)
        return
    result = stats.two_proportion_test(s1, n1, s2, n2, alpha=alpha)
    d = result.difference
    assert -1.0 <= d.lower <= d.estimate <= d.upper <= 1.0
    assert 0.0 <= result.p_value <= 1.0


# --- Welch --------------------------------------------------------------------------------

_A1 = [27.5, 21.0, 19.0, 23.6, 17.0, 17.9, 16.9, 20.1, 21.9, 22.6, 23.1, 19.6, 19.0, 21.7]
_A1 += [21.4]
_A2 = [27.1, 22.0, 20.8, 23.4, 23.4, 23.5, 25.8, 22.0, 24.8, 20.2, 21.9, 22.1, 22.9, 20.5]
_A2 += [24.4]


def test_welch_wikipedia_example_1() -> None:
    """Wikipedia, "Welch's t-test", worked example 1 (t 2.46, df 24.99, p 0.021; the sign
    there is A1 - A2). Four decimals from SciPy ttest_ind(equal_var=False): t 2.455356,
    df 24.988529, p 0.021378, 95% interval 0.349237 to 3.984096."""
    result = stats.welch_t_test_samples(_A1, _A2)
    assert r4(result.t) == 2.4554
    assert r4(result.df) == 24.9885
    assert r4(result.p_value) == 0.0214
    assert (r4(result.difference.lower), r4(result.difference.upper)) == (0.3492, 3.9841)
    assert result.method == "welch_t@1"


@settings(max_examples=100, deadline=None)
@given(
    m1=st.floats(min_value=-1e3, max_value=1e3),
    m2=st.floats(min_value=-1e3, max_value=1e3),
    s1=st.floats(min_value=0.01, max_value=100),
    s2=st.floats(min_value=0.01, max_value=100),
    n1=st.integers(min_value=2, max_value=10_000),
    n2=st.integers(min_value=2, max_value=10_000),
)
def test_welch_interval_contains_the_difference(
    m1: float, m2: float, s1: float, s2: float, n1: int, n2: int
) -> None:
    result = stats.welch_t_test(m1, s1, n1, m2, s2, n2)
    d = result.difference
    assert d.lower <= d.estimate <= d.upper
    assert 0.0 <= result.p_value <= 1.0
    assert min(n1, n2) - 1 - 1e-9 <= result.df <= n1 + n2 - 2 + 1e-9


# --- beta-binomial ------------------------------------------------------------------------


def _miller(a_a: float, b_a: float, a_b: int, b_b: float) -> float:
    """Evan Miller, "Formulas for Bayesian A/B Testing" (2015), closed form for whole a_B."""
    total = 0.0
    for i in range(a_b):
        total += math.exp(
            _lbeta(a_a + i, b_b + b_a) - math.log(b_b + i) - _lbeta(1 + i, b_b) - _lbeta(a_a, b_a)
        )
    return total


def _lbeta(a: float, b: float) -> float:
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [((100, 1000), (120, 1000), 0.9232), ((10, 100), (15, 100), 0.8533)],
)
def test_beta_binomial_matches_evan_miller_closed_form(
    a: tuple[int, int], b: tuple[int, int], expected: float
) -> None:
    """Evan Miller, "Formulas for Bayesian A/B Testing" (2015), with a uniform prior; the
    closed form gives 0.923183 and 0.853284 (also checked with SciPy betaln)."""
    result = stats.probability_b_beats_a(a[0], a[1], b[0], b[1])
    closed = _miller(a[0] + 1, a[1] - a[0] + 1, b[0] + 1, b[1] - b[0] + 1)
    assert r4(closed) == expected
    assert r4(result.probability_b_beats_a) == expected
    assert result.method == "beta_binomial@1"


@settings(max_examples=40, deadline=None)
@given(
    n1=st.integers(min_value=1, max_value=2000),
    n2=st.integers(min_value=1, max_value=2000),
    f1=st.floats(min_value=0, max_value=1),
    f2=st.floats(min_value=0, max_value=1),
)
def test_beta_binomial_is_a_probability_and_swaps_to_its_complement(
    n1: int, n2: int, f1: float, f2: float
) -> None:
    s1, s2 = round(f1 * n1), round(f2 * n2)
    ab = stats.probability_b_beats_a(s1, n1, s2, n2, points=1000).probability_b_beats_a
    ba = stats.probability_b_beats_a(s2, n2, s1, n1, points=1000).probability_b_beats_a
    assert 0.0 <= ab <= 1.0
    assert ab + ba == pytest.approx(1.0, abs=2e-4)
    if s1 == s2 and n1 == n2:
        assert ab == pytest.approx(0.5, abs=1e-6)


# --- Holm ---------------------------------------------------------------------------------


def test_holm_example() -> None:
    """Holm (1979) step-down on four p-values; the same as statsmodels multipletests
    (method='holm'): 0.01, 0.04, 0.03, 0.005 adjust to 0.03, 0.06, 0.06, 0.02."""
    result = stats.holm_adjust([0.01, 0.04, 0.03, Decimal("0.005")])
    assert tuple(r4(p) for p in result.adjusted) == (0.03, 0.06, 0.06, 0.02)
    assert result.rejected == (True, False, False, True)
    assert result.method == "holm@1"


@settings(max_examples=200, deadline=None)
@given(st.lists(st.floats(min_value=0, max_value=1), min_size=1, max_size=12))
def test_holm_never_lowers_a_p_value_and_keeps_order(ps: list[float]) -> None:
    result = stats.holm_adjust(ps)
    for p, adj in zip(ps, result.adjusted, strict=True):
        assert p <= adj <= 1.0
    ranked = sorted(zip(ps, result.adjusted, strict=True))
    assert all(x[1] <= y[1] for x, y in itertools.pairwise(ranked))


# --- alpha spending -----------------------------------------------------------------------


def test_obrien_fleming_lan_demets_five_looks() -> None:
    """DeMets and Lan, Stat Med 13:1341-1352 (1994), table I: five equally spaced looks,
    two-sided alpha 0.05, O'Brien-Fleming type spending: 4.877, 3.357, 2.680, 2.290, 2.031
    (three decimals printed; the R package ldbounds gives the same)."""
    plan = stats.obrien_fleming_spending(5)
    assert tuple(round(look.z_boundary, 3) for look in plan.looks) == (
        4.877,
        3.357,
        2.680,
        2.290,
        2.031,
    )
    assert plan.looks[-1].cumulative_alpha == 0.05
    assert math.isclose(math.fsum(look.alpha_spent for look in plan.looks), 0.05)
    assert plan.method == "obrien_fleming_lan_demets@1"


def test_obrien_fleming_single_look_is_the_fixed_test() -> None:
    """One look spends all of alpha: the boundary is z_{0.975} = 1.9600."""
    (look,) = stats.obrien_fleming_spending([1]).looks
    assert r4(look.z_boundary) == 1.9600
    assert r4(look.nominal_p) == 0.0500


def test_obrien_fleming_boundaries_fall_and_unequal_looks() -> None:
    plan = stats.obrien_fleming_spending([0.25, Decimal("0.6"), 1])
    zs = [look.z_boundary for look in plan.looks]
    assert zs == sorted(zs, reverse=True)
    assert all(look.alpha_spent > 0 for look in plan.looks)


# --- invalid input ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call",
    [
        lambda: stats.sample_size_two_proportions(0.1, 0.1),
        lambda: stats.sample_size_two_proportions(0, 0.1),
        lambda: stats.sample_size_two_proportions(0.1, 0.2, alpha=1),
        lambda: stats.sample_size_two_proportions(0.1, 0.2, power=0),
        lambda: stats.sample_size_two_means(0, 1),
        lambda: stats.sample_size_two_means(1, 0),
        lambda: stats.sample_size_two_means(1, 1, alpha=0),
        lambda: stats.wilson_interval(0, 0),
        lambda: stats.wilson_interval(5, 4),
        lambda: stats.wilson_interval(-1, 4),
        lambda: stats.wilson_interval(True, 4),
        lambda: stats.two_proportion_test(1, 0, 1, 10),
        lambda: stats.two_proportion_test(0, 10, 0, 10),
        lambda: stats.two_proportion_test(1, 10, 2, 10, alpha=1.5),
        lambda: stats.welch_t_test(1, 1, 1, 2, 1, 5),
        lambda: stats.welch_t_test(1, -1, 5, 2, 1, 5),
        lambda: stats.welch_t_test(1, 0, 5, 2, 0, 5),
        lambda: stats.welch_t_test(float("nan"), 1, 5, 2, 1, 5),
        lambda: stats.welch_t_test_samples([1.0], [1.0, 2.0]),
        lambda: stats.probability_b_beats_a(1, 0, 1, 10),
        lambda: stats.probability_b_beats_a(1, 10, 1, 10, prior_alpha=0),
        lambda: stats.holm_adjust([]),
        lambda: stats.holm_adjust([1.2]),
        lambda: stats.obrien_fleming_spending(0),
        lambda: stats.obrien_fleming_spending([0.5, 0.4, 1]),
        lambda: stats.obrien_fleming_spending([0.5, 0.9]),
        lambda: stats.obrien_fleming_spending(3, alpha=0),
        lambda: stats.normal_ppf(0),
    ],
)
def test_invalid_input_raises(call: object) -> None:
    assert callable(call)
    with pytest.raises(ValueError, match=r"\w") as raised:
        call()
    assert str(raised.value)  # every refusal says why
