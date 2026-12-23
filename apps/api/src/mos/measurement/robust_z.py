"""``robust_z@1``: is one day of a daily KPI series unusual? (backlog 8.3.1)

A deterministic, versioned method (P8 ground rules: statistics are code, never a model).

- The baseline is the same weekday in each of the 8 weeks before the day when all 8 have a
  value (weekly patterns, such as quiet weekends, are then expected), otherwise the values
  of the trailing 28 days. Days without a value are left out of the baseline, never
  counted as zero (CLAUDE.md constraint 6); fewer than 14 trailing values is thin history,
  and the check is ``unavailable`` with the reason.
- The score is the modified z-score of Iglewicz and Hoaglin (1993): the distance from the
  baseline median in units of the median absolute deviation (MAD) scaled by 1.4826, so it
  matches a standard z-score for normal data (their ``0.6745 (x - median) / MAD``). When
  the MAD is zero (more than half the baseline is one value) the mean absolute deviation
  scaled by 1.2533 is used instead; when both are zero the baseline is constant and no
  score exists, so the check is ``unavailable``.
- A score beyond 3.5 either way is unusual (Iglewicz and Hoaglin's recommended cut-off).
  The expected range is the median plus or minus 3.5 scaled deviations; for a KPI that is
  never negative (a cost, a count, a rate) its low end stops at the ``floor`` (zero), so a
  cost is never "usually -0.45". The floor only trims the range shown: the score is not
  changed by it.

All arithmetic is on ``Decimal``. An anomaly is observational: two things seen together,
never a cause.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final, Literal

METHOD: Final = "robust_z@1"
THRESHOLD: Final = Decimal("3.5")
MAD_SCALE: Final = Decimal("1.4826")
MEAN_AD_SCALE: Final = Decimal("1.2533")
TRAILING_DAYS: Final = 28
MIN_TRAILING: Final = 14
WEEKS: Final = 8
# Days before the checked day a series must reach back for either baseline.
LOOKBACK_DAYS: Final = WEEKS * 7
_PLACES: Final = Decimal("0.0001")

Mode = Literal["weekday", "trailing"]


@dataclass(frozen=True)
class Baseline:
    mode: Mode
    days: tuple[date, ...]
    values: tuple[Decimal, ...]


@dataclass(frozen=True)
class Check:
    day: date
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    value: Decimal | None = None
    baseline: Baseline | None = None
    median: Decimal | None = None
    # The scaled deviation the score is measured in (1.4826 MAD, or 1.2533 mean AD).
    spread: Decimal | None = None
    spread_kind: Literal["mad", "mean_ad"] | None = None
    score: Decimal | None = None
    expected_low: Decimal | None = None
    expected_high: Decimal | None = None
    anomaly: bool = False
    direction: Literal["up", "down"] | None = None


def median(values: Sequence[Decimal]) -> Decimal:
    if not values:
        raise ValueError("the median of nothing is undefined")
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def baseline(history: Mapping[date, Decimal | None], day: date) -> Baseline | str:
    """The values the day is compared with, or the reason there are not enough."""
    weekdays = [day - timedelta(days=7 * k) for k in range(WEEKS, 0, -1)]
    if all(history.get(d) is not None for d in weekdays):
        return Baseline("weekday", tuple(weekdays), tuple(_present(history, weekdays)))
    trailing = [day - timedelta(days=k) for k in range(TRAILING_DAYS, 0, -1)]
    days = tuple(d for d in trailing if history.get(d) is not None)
    if len(days) < MIN_TRAILING:
        return (
            f"thin history: {len(days)} of the {TRAILING_DAYS} days before {day} have a value; "
            f"at least {MIN_TRAILING} are needed"
        )
    return Baseline("trailing", days, tuple(_present(history, list(days))))


def _present(history: Mapping[date, Decimal | None], days: list[date]) -> list[Decimal]:
    out: list[Decimal] = []
    for d in days:
        v = history.get(d)
        if v is not None:
            out.append(v)
    return out


def check(
    history: Mapping[date, Decimal | None],
    day: date,
    value: Decimal | None,
    *,
    floor: Decimal | None = None,
) -> Check:
    """Score ``value`` on ``day`` against the days before it in ``history`` (days after it
    are ignored). ``None`` means no value, never zero. ``floor`` is the lowest value the KPI
    can take (zero for one that is never negative), or ``None`` when it has none."""
    if value is None:
        return Check(day, "unavailable", reason=f"no value for {day}")
    before = {d: v for d, v in history.items() if d < day}
    base = baseline(before, day)
    if isinstance(base, str):
        return Check(day, "unavailable", reason=base, value=value)
    m = median(base.values)
    deviations = [abs(v - m) for v in base.values]
    mad = median(deviations)
    if mad > 0:
        spread, kind = MAD_SCALE * mad, "mad"
    else:
        mean_ad = sum(deviations, Decimal(0)) / len(deviations)
        if mean_ad == 0:
            if value == m:
                return Check(
                    day,
                    "ok",
                    value=value,
                    baseline=base,
                    median=m,
                    score=Decimal(0).quantize(_PLACES),
                    expected_low=m,
                    expected_high=m,
                )
            return Check(
                day,
                "unavailable",
                reason=f"the baseline is constant ({_plain(m)}), so no robust score exists",
                value=value,
                baseline=base,
                median=m,
            )
        spread, kind = MEAN_AD_SCALE * mean_ad, "mean_ad"
    score = ((value - m) / spread).quantize(_PLACES, rounding=ROUND_HALF_EVEN)
    unusual = abs(score) > THRESHOLD
    width = THRESHOLD * spread
    return Check(
        day,
        "ok",
        value=value,
        baseline=base,
        median=m,
        spread=spread,
        spread_kind="mad" if kind == "mad" else "mean_ad",
        score=score,
        expected_low=m - width if floor is None else max(floor, m - width),
        expected_high=m + width,
        anomaly=unusual,
        direction=("up" if value > m else "down") if unusual else None,
    )


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")
