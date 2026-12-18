"""An experiment's analysis as pure code (backlog 8.1.3): each arm against the control, and
the conclusion it proposes.

No database and no model. Inputs are what ``mos.experiments.results`` read from
``measurement`` for each arm's posts; the statistics are ``mos.measurement.stats``.

- Two proportions: the arm's successes and trials summed over its posts; the pooled z
  test with Newcombe's interval for the difference (arm minus control, in the KPI's
  percent), and the Beta-binomial chance the arm beats the control (in the KPI's better
  direction).
- Two means: one value of the KPI per post; Welch's t test and its interval. No posterior.
- Several arms: Holm-adjusted p-values at the design's alpha.
- The sample is reached when every arm has the planned sample per arm. ``information`` is
  the smallest arm's share of it (at most 1).

The conclusion, in this order:

1. ``inconclusive`` when any arm has no usable numbers (missing is never zero) or the test
   is undefined for them (no variance, ...), with the reason.
2. Sample reached: ``winner`` when an arm differs from the control at the adjusted level
   (the best such arm in the KPI's better direction; the control when every such arm is
   worse), else ``no_difference``.
3. Sample not reached, O'Brien-Fleming: ``winner`` when, at the newest look the
   information has passed, an arm's |z| (Welch's t for means) reaches that look's
   boundary. The boundaries are already at alpha / comparisons.
4. Otherwise ``stopped_early`` when a person stopped the experiment, else ``inconclusive``
   ("not enough data yet").
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from mos.measurement import stats

METHOD = "experiment_analysis@1"
Conclusion = Literal["winner", "no_difference", "inconclusive", "stopped_early"]
_HUNDRED = 100.0


@dataclass(frozen=True)
class ArmData:
    arm_id: UUID
    is_control: bool
    posts: int
    # Two proportions: sums over the arm's posts; None when an input is missing.
    successes: int | None = None
    trials: int | None = None
    # Two means: the KPI's value for each post with one.
    values: tuple[Decimal, ...] = ()
    # Why the arm has no usable numbers, if it has none.
    reason: str | None = None


@dataclass(frozen=True)
class ArmResult:
    arm_id: UUID
    is_control: bool
    posts: int
    sample: int | None
    successes: int | None
    value: float | None  # the arm's KPI: a rate in percent, or the mean per post
    sd: float | None
    status: Literal["ok", "unavailable"]
    reason: str | None
    sample_reached: bool
    # Against the control (None for the control itself).
    effect: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    confidence: float | None = None
    statistic: float | None = None  # z, or Welch's t
    p_value: float | None = None
    p_adjusted: float | None = None
    probability_beats_control: float | None = None
    method: str | None = None


@dataclass(frozen=True)
class Design:
    test: Literal["two_proportions", "two_means"]
    alpha: float
    required_per_arm: int
    higher_is_better: bool
    boundaries: dict[str, Any] | None
    stopped: bool


@dataclass(frozen=True)
class Analysis:
    results: tuple[ArmResult, ...]
    conclusion: Conclusion
    winner_arm_id: UUID | None
    reason: str
    sample_reached: bool
    information: float
    look: int | None
    method: str = METHOD
    notes: tuple[str, ...] = field(default_factory=tuple)


def _sample(arm: ArmData, test: str) -> int | None:
    if arm.reason is not None:
        return None
    if test == "two_proportions":
        return arm.trials
    return len(arm.values)


def analyse(design: Design, arms: Sequence[ArmData]) -> Analysis:
    controls = [a for a in arms if a.is_control]
    if len(controls) != 1 or len(arms) < 2:
        raise ValueError("an analysis needs one control and at least one other arm")
    control = controls[0]
    others = [a for a in arms if not a.is_control]
    sign = 1.0 if design.higher_is_better else -1.0
    samples = {a.arm_id: _sample(a, design.test) for a in arms}
    known = [s for s in samples.values() if s is not None]
    information = min(1.0, min(known) / design.required_per_arm) if len(known) == len(arms) else 0.0
    reached = len(known) == len(arms) and all(s >= design.required_per_arm for s in known)

    def base(a: ArmData, status: Literal["ok", "unavailable"], reason: str | None) -> ArmResult:
        s = samples[a.arm_id]
        value, sd = _summary(a, design.test) if status == "ok" else (None, None)
        return ArmResult(
            a.arm_id,
            a.is_control,
            a.posts,
            s,
            a.successes if design.test == "two_proportions" else None,
            value,
            sd,
            status,
            reason,
            s is not None and s >= design.required_per_arm,
        )

    missing = [a for a in arms if a.reason is not None]
    if missing:
        reason = f"not every arm has numbers yet: {missing[0].reason}"
        results = tuple(
            base(a, "unavailable", a.reason) if a.reason else base(a, "ok", None) for a in arms
        )
        return Analysis(results, "inconclusive", None, reason, False, information, None)

    compared: list[ArmResult] = []
    try:
        for a in others:
            compared.append(_compare(design, control, a))
    except ValueError as exc:
        results = tuple(base(a, "ok", None) for a in arms)
        reason = f"the test is not defined for these numbers: {exc}"
        return Analysis(results, "inconclusive", None, reason, reached, information, None)
    holm = stats.holm_adjust([r.p_value or 0.0 for r in compared], alpha=design.alpha)
    compared = [_with(r, p_adjusted=adj) for r, adj in zip(compared, holm.adjusted, strict=True)]
    results = (base(control, "ok", None), *compared)

    def pick(winners: list[ArmResult]) -> UUID:
        better = [r for r in winners if (r.effect or 0.0) * sign > 0]
        if not better:
            return control.arm_id
        return max(better, key=lambda r: (r.effect or 0.0) * sign).arm_id

    if reached:
        winners = [r for r, rej in zip(compared, holm.rejected, strict=True) if rej]
        if winners:
            won = pick(winners)
            return Analysis(
                results,
                "winner",
                won,
                "the sample was reached and an arm differs from the control at the adjusted level",
                True,
                information,
                None,
            )
        return Analysis(
            results,
            "no_difference",
            None,
            "the sample was reached and no arm differs from the control at the adjusted level",
            True,
            information,
            None,
        )
    look = _look(design.boundaries, information)
    if look is not None and design.boundaries is not None:
        bound = float(design.boundaries["looks"][look - 1]["z_boundary"])
        crossed = [r for r in compared if abs(r.statistic or 0.0) >= bound]
        if crossed:
            return Analysis(
                results,
                "winner",
                pick(crossed),
                f"an arm crossed the O'Brien-Fleming boundary at look {look} (|z| >= {bound:.4f})",
                False,
                information,
                look,
            )
    if design.stopped:
        return Analysis(
            results,
            "stopped_early",
            None,
            "stopped before the planned sample was reached",
            False,
            information,
            look,
        )
    return Analysis(
        results,
        "inconclusive",
        None,
        "not enough data yet: the planned sample per arm is not reached",
        False,
        information,
        look,
    )


def _look(boundaries: dict[str, Any] | None, information: float) -> int | None:
    """The newest interim look the information has passed (1-based), if any."""
    if boundaries is None:
        return None
    passed = [
        i + 1
        for i, look in enumerate(boundaries["looks"])
        if information + 1e-12 >= float(look["information"])
    ]
    return passed[-1] if passed else None


def _summary(a: ArmData, test: str) -> tuple[float | None, float | None]:
    if test == "two_proportions":
        if not a.trials or a.successes is None:
            return None, None
        return _HUNDRED * a.successes / a.trials, None
    vals = [float(v) for v in a.values]
    if not vals:
        return None, None
    mean = sum(vals) / len(vals)
    if len(vals) < 2:
        return mean, None
    var = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
    return mean, var**0.5


def _with(r: ArmResult, **changes: Any) -> ArmResult:
    data = {k: getattr(r, k) for k in r.__dataclass_fields__}
    data.update(changes)
    return ArmResult(**data)


def _compare(design: Design, control: ArmData, arm: ArmData) -> ArmResult:
    value, sd = _summary(arm, design.test)
    sample = _sample(arm, design.test)
    reached = sample is not None and sample >= design.required_per_arm
    if design.test == "two_proportions":
        if None in (control.successes, control.trials, arm.successes, arm.trials):
            raise ValueError("a share needs successes and trials in both arms")
        cs, ct = int(control.successes or 0), int(control.trials or 0)
        as_, at = int(arm.successes or 0), int(arm.trials or 0)
        t = stats.two_proportion_test(cs, ct, as_, at, alpha=design.alpha)
        beat = stats.probability_b_beats_a(cs, ct, as_, at)
        chance = beat.probability_b_beats_a
        return ArmResult(
            arm.arm_id,
            False,
            arm.posts,
            sample,
            arm.successes,
            value,
            None,
            "ok",
            None,
            reached,
            effect=_HUNDRED * t.difference.estimate,
            ci_low=_HUNDRED * t.difference.lower,
            ci_high=_HUNDRED * t.difference.upper,
            confidence=t.difference.confidence,
            statistic=t.z,
            p_value=t.p_value,
            probability_beats_control=chance if design.higher_is_better else 1.0 - chance,
            method=f"{t.method}+{beat.method}",
        )
    w = stats.welch_t_test_samples(
        [float(v) for v in control.values], [float(v) for v in arm.values], alpha=design.alpha
    )
    return ArmResult(
        arm.arm_id,
        False,
        arm.posts,
        sample,
        None,
        value,
        sd,
        "ok",
        None,
        reached,
        effect=w.difference.estimate,
        ci_low=w.difference.lower,
        ci_high=w.difference.upper,
        confidence=w.difference.confidence,
        statistic=w.t,
        p_value=w.p_value,
        method=w.method,
    )
