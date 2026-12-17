"""Experiment statistics: sample sizes, tests, intervals, posteriors and interim boundaries.

Pure functions, no database and no randomness: the same inputs always give the same result,
so a stored analysis can be replayed. Every result carries ``method``, a versioned name such
as ``two_proportion@1``; a change to a formula bumps the version.

Inputs are counts (``int``) and rates, means, deviations or levels (``int``, ``float`` or
``Decimal``); results are floats. Nothing here returns 0 for "unknown": invalid input (zero
trials, ``alpha`` outside (0, 1), a negative deviation, ...) and statistics that are not
defined for the data (a pooled rate of exactly 0 or 1, no variance in either group) raise
``ValueError`` with the reason.

The special functions (normal distribution and quantile, regularized incomplete beta,
Student t) are implemented here with the standard library, so the API needs no SciPy.

Sources for the formulas:

- Sample size for two proportions: Fleiss, Levin and Paik, *Statistical Methods for Rates
  and Proportions*, 3rd ed. (2003), eq. 4.14 (no continuity correction).
- Sample size for two means: the normal approximation ``2 (z_a + z_b)^2 sd^2 / delta^2``
  (e.g. Chow, Shao and Wang, *Sample Size Calculations in Clinical Research*, sec. 3.2).
- Wilson score interval: Wilson (1927); Newcombe, Stat Med 17:857-872 (1998), method 3.
- Interval for a difference of proportions: Newcombe, Stat Med 17:873-890 (1998), method 10
  (hybrid score, no continuity correction).
- Welch's t test: Welch, Biometrika 34:28-35 (1947), Welch-Satterthwaite degrees of freedom.
- Chance B beats A: Beta posteriors with a Beta prior, integrated numerically.
- Holm step-down adjustment: Holm, Scand J Statist 6:65-70 (1979).
- Alpha spending: Lan and DeMets, Biometrika 70:659-663 (1983), O'Brien-Fleming type
  function ``2 - 2 Phi(z_{a/2} / sqrt(t))`` applied to each side at level ``a/2``;
  boundaries by recursive numerical integration (Armitage, McPherson and Rowe, 1969).
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

Real = int | float | Decimal

SAMPLE_SIZE_PROPORTIONS = "sample_size_two_proportions@1"
SAMPLE_SIZE_MEANS = "sample_size_two_means@1"
WILSON = "wilson@1"
TWO_PROPORTION = "two_proportion@1"
WELCH = "welch_t@1"
BETA_BINOMIAL = "beta_binomial@1"
HOLM = "holm@1"
OBRIEN_FLEMING = "obrien_fleming_lan_demets@1"

_SQRT2 = math.sqrt(2.0)


# --- input checks -------------------------------------------------------------------------


def _real(name: str, value: Real) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise ValueError(f"{name} must be a number")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _open_unit(name: str, value: Real) -> float:
    out = _real(name, value)
    if not 0.0 < out < 1.0:
        raise ValueError(f"{name} must be strictly between 0 and 1")
    return out


def _count(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")
    if value < 0:
        raise ValueError(f"{name} must not be negative")
    return value


def _trials(successes: int, trials: int, label: str) -> tuple[int, int]:
    s = _count(f"{label} successes", successes)
    n = _count(f"{label} trials", trials)
    if n == 0:
        raise ValueError(f"{label} has zero trials")
    if s > n:
        raise ValueError(f"{label} successes exceed trials")
    return s, n


# --- special functions --------------------------------------------------------------------


def normal_cdf(x: float) -> float:
    """Standard normal distribution function."""
    return 0.5 * math.erfc(-x / _SQRT2)


def normal_sf(x: float) -> float:
    """Standard normal upper tail ``1 - Phi(x)``, accurate far into the tail."""
    return 0.5 * math.erfc(x / _SQRT2)


def normal_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


# Acklam's rational approximation, refined with Newton steps on erfc.
_A: tuple[float, ...] = (-39.69683028665376, 220.9460984245205, -275.9285104469687)
_A += (138.3577518672690, -30.66479806614716, 2.506628277459239)
_B: tuple[float, ...] = (-54.47609879822406, 161.5858368580409, -155.6989798598866)
_B += (66.80131188771972, -13.28068155288572)
_C: tuple[float, ...] = (-0.007784894002430293, -0.3223964580411365, -2.400758277161838)
_C += (-2.549732539343734, 4.374664141464968, 2.938163982698783)
_D: tuple[float, ...] = (0.007784695709041462, 0.3224671290700398, 2.445134137142996)
_D += (3.754408661907416,)


def normal_ppf(p: float) -> float:
    """Standard normal quantile for ``0 < p < 1``."""
    if not 0.0 < p < 1.0:
        raise ValueError("a normal quantile needs a probability strictly between 0 and 1")
    lo = 0.02425
    if p < lo or p > 1.0 - lo:
        q = math.sqrt(-2.0 * math.log(p if p < lo else 1.0 - p))
        x = (((((_C[0] * q + _C[1]) * q + _C[2]) * q + _C[3]) * q + _C[4]) * q + _C[5]) / (
            (((_D[0] * q + _D[1]) * q + _D[2]) * q + _D[3]) * q + 1.0
        )
        if p > lo:
            x = -x
    else:
        q = p - 0.5
        r = q * q
        x = (
            (((((_A[0] * r + _A[1]) * r + _A[2]) * r + _A[3]) * r + _A[4]) * r + _A[5])
            * q
            / (((((_B[0] * r + _B[1]) * r + _B[2]) * r + _B[3]) * r + _B[4]) * r + 1.0)
        )
    for _ in range(3):
        err = (normal_cdf(x) - p) if p < 0.5 else (p - 1.0 + normal_sf(x))
        pdf = normal_pdf(x)
        if pdf == 0.0:
            break
        x -= err / pdf
    return x


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 100_000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            return h
    raise ArithmeticError("the incomplete beta continued fraction did not converge")


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """``I_x(a, b)`` for ``a, b > 0`` and ``0 <= x <= 1``."""
    if not (a > 0.0 and b > 0.0):
        raise ValueError("the incomplete beta needs positive shape parameters")
    if not 0.0 <= x <= 1.0:
        raise ValueError("the incomplete beta needs 0 <= x <= 1")
    if x == 0.0 or x == 1.0:
        return x
    log_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    front = math.exp(log_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def student_t_sf(t: float, df: float) -> float:
    """Upper tail ``P(T > t)`` of Student's t with ``df > 0`` (not necessarily whole)."""
    if not df > 0.0:
        raise ValueError("Student's t needs positive degrees of freedom")
    tail = 0.5 * regularized_incomplete_beta(df / 2.0, 0.5, df / (df + t * t))
    return tail if t >= 0 else 1.0 - tail


def student_t_ppf(p: float, df: float) -> float:
    """Quantile of Student's t, by bisection on the distribution function."""
    if not 0.0 < p < 1.0:
        raise ValueError("a t quantile needs a probability strictly between 0 and 1")
    if p == 0.5:
        return 0.0
    upper = p > 0.5
    tail = 1.0 - p if upper else p
    lo, hi = 0.0, 1.0
    while student_t_sf(hi, df) > tail:
        hi *= 2.0
        if hi > 1e12:
            raise ArithmeticError("the t quantile is out of range")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if student_t_sf(mid, df) > tail:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13 * max(1.0, hi):
            break
    x = 0.5 * (lo + hi)
    return x if upper else -x


# --- sample size --------------------------------------------------------------------------


@dataclass(frozen=True)
class SampleSize:
    per_arm: int
    exact_per_arm: float
    alpha: float
    power: float
    method: str


def sample_size_two_proportions(
    rate_a: Real, rate_b: Real, *, alpha: Real = 0.05, power: Real = 0.8
) -> SampleSize:
    """Required trials per arm to tell ``rate_a`` from ``rate_b`` (two-sided, equal arms)."""
    p1 = _open_unit("rate_a", rate_a)
    p2 = _open_unit("rate_b", rate_b)
    a = _open_unit("alpha", alpha)
    pw = _open_unit("power", power)
    if p1 == p2:
        raise ValueError("the two rates are equal: no effect to detect")
    z_a = normal_ppf(1.0 - a / 2.0)
    z_b = normal_ppf(pw)
    pbar = (p1 + p2) / 2.0
    root = z_a * math.sqrt(2.0 * pbar * (1.0 - pbar)) + z_b * math.sqrt(
        p1 * (1.0 - p1) + p2 * (1.0 - p2)
    )
    exact = root * root / ((p1 - p2) ** 2)
    return SampleSize(_ceil(exact), exact, a, pw, SAMPLE_SIZE_PROPORTIONS)


def sample_size_two_means(
    difference: Real, sd: Real, *, alpha: Real = 0.05, power: Real = 0.8
) -> SampleSize:
    """Required observations per arm to detect a mean ``difference`` with common ``sd``."""
    d = _real("difference", difference)
    s = _real("sd", sd)
    a = _open_unit("alpha", alpha)
    pw = _open_unit("power", power)
    if d == 0.0:
        raise ValueError("the difference is zero: no effect to detect")
    if s <= 0.0:
        raise ValueError("sd must be positive")
    z = normal_ppf(1.0 - a / 2.0) + normal_ppf(pw)
    exact = 2.0 * (z * s / d) ** 2
    return SampleSize(_ceil(exact), exact, a, pw, SAMPLE_SIZE_MEANS)


def _ceil(x: float) -> int:
    # Guard against 63.000000000001 from rounding error becoming 64.
    return max(1, math.ceil(x - 1e-9))


# --- proportions --------------------------------------------------------------------------


@dataclass(frozen=True)
class Interval:
    estimate: float
    lower: float
    upper: float
    confidence: float
    method: str


def wilson_interval(successes: int, trials: int, *, confidence: Real = 0.95) -> Interval:
    """Wilson score interval for one rate."""
    s, n = _trials(successes, trials, "the sample")
    conf = _open_unit("confidence", confidence)
    return _wilson(s, n, normal_ppf(1.0 - (1.0 - conf) / 2.0), conf)


def _wilson(s: int, n: int, z: float, conf: float) -> Interval:
    p = s / n
    z2 = z * z
    centre = p + z2 / (2 * n)
    half = z * math.sqrt(p * (1.0 - p) / n + z2 / (4 * n * n))
    denom = 1.0 + z2 / n
    lower = 0.0 if s == 0 else (centre - half) / denom
    upper = 1.0 if s == n else (centre + half) / denom
    return Interval(p, min(lower, p), max(upper, p), conf, WILSON)


@dataclass(frozen=True)
class TwoProportionResult:
    rate_a: Interval
    rate_b: Interval
    difference: Interval  # rate_b - rate_a, Newcombe hybrid score interval
    z: float
    p_value: float  # two-sided, pooled standard error
    alpha: float
    significant: bool
    method: str


def two_proportion_test(
    successes_a: int,
    trials_a: int,
    successes_b: int,
    trials_b: int,
    *,
    alpha: Real = 0.05,
) -> TwoProportionResult:
    """Pooled two-proportion z test of B against A with Wilson and Newcombe intervals."""
    s1, n1 = _trials(successes_a, trials_a, "arm A")
    s2, n2 = _trials(successes_b, trials_b, "arm B")
    a = _open_unit("alpha", alpha)
    pooled = (s1 + s2) / (n1 + n2)
    if pooled in (0.0, 1.0):
        raise ValueError("the test is undefined when every trial has the same outcome")
    conf = 1.0 - a
    z_crit = normal_ppf(1.0 - a / 2.0)
    wa = _wilson(s1, n1, z_crit, conf)
    wb = _wilson(s2, n2, z_crit, conf)
    diff = wb.estimate - wa.estimate
    lower = diff - math.sqrt((wb.estimate - wb.lower) ** 2 + (wa.upper - wa.estimate) ** 2)
    upper = diff + math.sqrt((wb.upper - wb.estimate) ** 2 + (wa.estimate - wa.lower) ** 2)
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2))
    z = diff / se
    p_value = min(1.0, 2.0 * normal_sf(abs(z)))
    return TwoProportionResult(
        rate_a=wa,
        rate_b=wb,
        difference=Interval(diff, min(lower, diff), max(upper, diff), conf, TWO_PROPORTION),
        z=z,
        p_value=p_value,
        alpha=a,
        significant=p_value < a,
        method=TWO_PROPORTION,
    )


# --- means --------------------------------------------------------------------------------


@dataclass(frozen=True)
class WelchResult:
    difference: Interval  # mean_b - mean_a, Welch interval
    t: float
    df: float
    p_value: float  # two-sided
    alpha: float
    significant: bool
    method: str


def welch_t_test(
    mean_a: Real,
    sd_a: Real,
    n_a: int,
    mean_b: Real,
    sd_b: Real,
    n_b: int,
    *,
    alpha: Real = 0.05,
) -> WelchResult:
    """Welch's unequal-variance t test of B against A from summary statistics."""
    m1, m2 = _real("mean_a", mean_a), _real("mean_b", mean_b)
    s1, s2 = _real("sd_a", sd_a), _real("sd_b", sd_b)
    n1, n2 = _count("n_a", n_a), _count("n_b", n_b)
    a = _open_unit("alpha", alpha)
    if n1 < 2 or n2 < 2:
        raise ValueError("each arm needs at least two observations")
    if s1 < 0.0 or s2 < 0.0:
        raise ValueError("a standard deviation must not be negative")
    v1, v2 = s1 * s1 / n1, s2 * s2 / n2
    if v1 + v2 == 0.0:
        raise ValueError("the test is undefined when neither arm varies")
    se = math.sqrt(v1 + v2)
    df = (v1 + v2) ** 2 / (v1 * v1 / (n1 - 1) + v2 * v2 / (n2 - 1))
    diff = m2 - m1
    t = diff / se
    p_value = min(1.0, 2.0 * student_t_sf(abs(t), df))
    half = student_t_ppf(1.0 - a / 2.0, df) * se
    return WelchResult(
        difference=Interval(diff, diff - half, diff + half, 1.0 - a, WELCH),
        t=t,
        df=df,
        p_value=p_value,
        alpha=a,
        significant=p_value < a,
        method=WELCH,
    )


def welch_t_test_samples(
    sample_a: Sequence[Real], sample_b: Sequence[Real], *, alpha: Real = 0.05
) -> WelchResult:
    """Welch's t test from raw observations."""
    ma, sa = _mean_sd([_real("sample_a value", v) for v in sample_a], "sample_a")
    mb, sb = _mean_sd([_real("sample_b value", v) for v in sample_b], "sample_b")
    return welch_t_test(ma, sa, len(sample_a), mb, sb, len(sample_b), alpha=alpha)


def _mean_sd(values: list[float], name: str) -> tuple[float, float]:
    if len(values) < 2:
        raise ValueError(f"{name} needs at least two observations")
    mean = math.fsum(values) / len(values)
    var = math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return mean, math.sqrt(var)


# --- Bayesian -----------------------------------------------------------------------------


@dataclass(frozen=True)
class BeatProbability:
    probability_b_beats_a: float
    posterior_a: tuple[float, float]
    posterior_b: tuple[float, float]
    method: str


def probability_b_beats_a(
    successes_a: int,
    trials_a: int,
    successes_b: int,
    trials_b: int,
    *,
    prior_alpha: Real = 1,
    prior_beta: Real = 1,
    points: int = 4000,
) -> BeatProbability:
    """``P(p_B > p_A)`` under independent Beta posteriors (deterministic integration).

    Computed as the Stieltjes integral of ``1 - F_B`` against ``F_A`` with the trapezoid
    rule on a grid that covers both posteriors to 12 standard deviations, so it is exact up
    to quadrature error (well below 1e-6 at the default grid) and needs no sampling.
    """
    s1, n1 = _trials(successes_a, trials_a, "arm A")
    s2, n2 = _trials(successes_b, trials_b, "arm B")
    pa, pb = _real("prior_alpha", prior_alpha), _real("prior_beta", prior_beta)
    if pa <= 0.0 or pb <= 0.0:
        raise ValueError("the prior's parameters must be positive")
    if isinstance(points, bool) or not isinstance(points, int) or points < 100:
        raise ValueError("points must be a whole number of at least 100")
    a1, b1 = s1 + pa, n1 - s1 + pb
    a2, b2 = s2 + pa, n2 - s2 + pb
    lo, hi = 1.0, 0.0
    for a, b in ((a1, b1), (a2, b2)):
        mean = a / (a + b)
        sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1.0)))
        lo, hi = min(lo, mean - 12.0 * sd), max(hi, mean + 12.0 * sd)
    lo, hi = max(0.0, lo), min(1.0, hi)
    step = (hi - lo) / points
    total = 0.0
    f_prev = regularized_incomplete_beta(a1, b1, lo)
    g_prev = 1.0 - regularized_incomplete_beta(a2, b2, lo)
    # Mass of A below the grid: there B is (almost surely) above it.
    total += f_prev * g_prev
    for i in range(1, points + 1):
        x = hi if i == points else lo + i * step
        f = regularized_incomplete_beta(a1, b1, x)
        g = 1.0 - regularized_incomplete_beta(a2, b2, x)
        total += (f - f_prev) * (g + g_prev) / 2.0
        f_prev, g_prev = f, g
    prob = min(1.0, max(0.0, total))
    return BeatProbability(prob, (a1, b1), (a2, b2), BETA_BINOMIAL)


# --- multiple arms ------------------------------------------------------------------------


@dataclass(frozen=True)
class HolmResult:
    p_values: tuple[float, ...]
    adjusted: tuple[float, ...]  # same order as the input
    rejected: tuple[bool, ...]
    alpha: float
    method: str


def holm_adjust(p_values: Sequence[Real], *, alpha: Real = 0.05) -> HolmResult:
    """Holm step-down adjusted p-values for several arms against one control."""
    ps = tuple(_real("p-value", p) for p in p_values)
    a = _open_unit("alpha", alpha)
    if not ps:
        raise ValueError("at least one p-value is needed")
    if any(not 0.0 <= p <= 1.0 for p in ps):
        raise ValueError("p-values must be between 0 and 1")
    m = len(ps)
    order = sorted(range(m), key=lambda i: (ps[i], i))
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[i]))
        adjusted[i] = running
    return HolmResult(ps, tuple(adjusted), tuple(x <= a for x in adjusted), a, HOLM)


# --- interim looks ------------------------------------------------------------------------


@dataclass(frozen=True)
class Look:
    information: float  # fraction of the planned sample, in (0, 1]
    cumulative_alpha: float
    alpha_spent: float  # at this look
    z_boundary: float  # stop if |z| >= this
    nominal_p: float  # the same boundary as a two-sided p-value


@dataclass(frozen=True)
class SpendingPlan:
    looks: tuple[Look, ...]
    alpha: float
    method: str


def obrien_fleming_spending(
    looks: int | Sequence[Real], *, alpha: Real = 0.05, grid: int = 1001
) -> SpendingPlan:
    """Two-sided group sequential boundaries from the Lan-DeMets O'Brien-Fleming function.

    ``looks`` is the number of equally spaced looks or the information fractions of the
    pre-declared looks (increasing, the last one 1). Each side spends ``alpha / 2`` with the
    O'Brien-Fleming type function, so the two-sided alpha spent by information ``t`` is
    ``2 (2 - 2 Phi(z_{1 - alpha/4} / sqrt(t)))`` (the convention of DeMets and Lan 1994 and
    of the R packages ldbounds and gsDesign). Each boundary is found so that the chance of
    first crossing at that look, under no difference, equals the alpha spent there.
    """
    a = _open_unit("alpha", alpha)
    fractions = _fractions(looks)
    if isinstance(grid, bool) or not isinstance(grid, int) or grid < 101:
        raise ValueError("grid must be a whole number of at least 101")
    z_side = normal_ppf(1.0 - a / 4.0)
    cumulative = [min(a, 4.0 * normal_sf(z_side / math.sqrt(t))) for t in fractions]
    cumulative[-1] = a
    out: list[Look] = []
    # Sub-density of the score process B(t) = Z(t) sqrt(t) over the continuation region.
    xs: list[float] = []
    dens: list[float] = []
    weights: list[float] = []
    old_xs: list[float] = []
    old_dens: list[float] = []
    old_w: list[float] = []
    prev_t = 0.0
    prev_cum = 0.0
    for k, t in enumerate(fractions):
        spend = cumulative[k] - prev_cum
        dt = t - prev_t
        sd = math.sqrt(dt)
        if k == 0:
            c = normal_ppf(1.0 - spend / 2.0) if spend > 0.0 else math.inf
        else:
            c = _solve_boundary(xs, dens, weights, t, sd, spend)
        if math.isinf(c):
            raise ValueError("the alpha spent at a look is too small to compute a boundary")
        out.append(Look(t, cumulative[k], spend, c, 2.0 * normal_sf(c)))
        if k + 1 < len(fractions):
            xs, weights = _simpson_grid(c * math.sqrt(t), grid)
            if k == 0:
                dens = [normal_pdf(x / sd) / sd for x in xs]
            else:
                dens = [
                    math.fsum(
                        w * f * normal_pdf((x - y) / sd) / sd
                        for y, f, w in zip(old_xs, old_dens, old_w, strict=True)
                    )
                    for x in xs
                ]
        old_xs, old_dens, old_w = xs, dens, weights
        prev_t, prev_cum = t, cumulative[k]
    return SpendingPlan(tuple(out), a, OBRIEN_FLEMING)


def _fractions(looks: int | Sequence[Real]) -> list[float]:
    if isinstance(looks, bool):
        raise ValueError("looks must be a count or a list of information fractions")
    if isinstance(looks, int):
        if not 1 <= looks <= 50:
            raise ValueError("the number of looks must be between 1 and 50")
        return [(i + 1) / looks for i in range(looks)]
    fractions = [_real("information fraction", t) for t in looks]
    if not 1 <= len(fractions) <= 50:
        raise ValueError("the number of looks must be between 1 and 50")
    if any(t <= 0.0 or t > 1.0 for t in fractions):
        raise ValueError("information fractions must be in (0, 1]")
    if any(b <= a for a, b in itertools.pairwise(fractions)):
        raise ValueError("information fractions must increase")
    if fractions[-1] != 1.0:
        raise ValueError("the last look must be at the full sample (information 1)")
    return fractions


def _simpson_grid(half_width: float, n: int) -> tuple[list[float], list[float]]:
    n = n if n % 2 == 1 else n + 1
    h = 2.0 * half_width / (n - 1)
    xs = [-half_width + i * h for i in range(n)]
    ws = [(h / 3.0) * (1.0 if i in (0, n - 1) else (4.0 if i % 2 else 2.0)) for i in range(n)]
    return xs, ws


def _solve_boundary(
    xs: list[float], dens: list[float], ws: list[float], t: float, sd: float, spend: float
) -> float:
    root_t = math.sqrt(t)

    def crossing(c: float) -> float:
        b = c * root_t
        return math.fsum(
            w * f * (normal_sf((b - x) / sd) + normal_sf((b + x) / sd))
            for x, f, w in zip(xs, dens, ws, strict=True)
        )

    if spend <= 0.0:
        return math.inf
    lo, hi = 0.0, 40.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if crossing(mid) > spend:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10:
            break
    return 0.5 * (lo + hi)
