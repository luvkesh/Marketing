"""Response curves (backlog H.4.1), method ``curve@1``. Pure code: no model and no database.

For one channel, each day with spend in the history window and a reported count (clicks,
conversions or impressions) is a point ``(spend s, count y)``. The curve is

    y + 1 = a * s ** b,   0 < b <= 1

fitted by least squares on ``ln(y + 1) = ln a + b ln s``. ``b`` at most 1 means each extra
rupee buys no more than the one before (diminishing returns); a fit above 1 is held at 1 and
``a`` refitted, a fit at or below 0 (more spend never brought more) is held at ``MIN_B``
with a note. The ``+ 1`` keeps days with a count of 0.

Quality is the fit's R² in log space: ``good`` from 0.5, ``fair`` from 0.2, else ``poor``.
The range is an 80% band from the spread of the fit's errors (``exp(±1.2816 sigma)`` on
``y + 1``), applied to every day of a plan alike, which is wider than treating days as
independent: a forecast should not look surer than its history.

Fewer than ``MIN_DAYS`` days with spend and a count gives no curve, with the reason: missing
is not zero, and a day with spend but no reported count is left out, not read as 0.
"""

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Final

METHOD: Final = "curve@1"
MIN_DAYS: Final = 14
MIN_B: Final = 0.05
Z80: Final = 1.2816
# A daily spend this far past the most the history shows is a stretch.
STRETCH: Final = 1.25


@dataclass(frozen=True)
class Curve:
    channel: str
    a: float
    b: float
    sigma: float
    r2: float
    days: int
    first_day: date
    last_day: date
    min_daily_minor: int
    max_daily_minor: int
    notes: list[str] = field(default_factory=list)

    @property
    def quality(self) -> str:
        if self.r2 >= 0.5:
            return "good"
        if self.r2 >= 0.2:
            return "fair"
        return "poor"


@dataclass(frozen=True)
class NoCurve:
    channel: str
    days: int
    reason: str


@dataclass(frozen=True)
class Forecast:
    mid: int
    low: int
    high: int
    notes: list[str]


def fit(channel: str, spend: dict[date, int], counts: dict[date, Decimal]) -> Curve | NoCurve:
    """The channel's curve from its days with both spend (minor units) and a count."""
    days = sorted(d for d, s in spend.items() if s > 0 and d in counts)
    if len(days) < MIN_DAYS:
        return NoCurve(
            channel,
            len(days),
            f"{len(days)} days with both spend and a reported count; a curve needs {MIN_DAYS}.",
        )
    xs = [math.log(spend[d]) for d in days]
    ys = [math.log(float(counts[d]) + 1.0) for d in days]
    n = len(days)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    notes: list[str] = []
    if sxx == 0:
        return NoCurve(channel, n, "the channel spent the same every day, so no curve shows")
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    if b > 1:
        b = 1.0
        notes.append("Held at no better than proportional: history suggested more.")
    elif b <= 0:
        b = MIN_B
        notes.append("More spend did not bring more in this history; read this curve with care.")
    ln_a = my - b * mx
    residuals = [y - (ln_a + b * x) for x, y in zip(xs, ys, strict=True)]
    sse = sum(r * r for r in residuals)
    sst = sum((y - my) ** 2 for y in ys)
    r2 = 0.0 if sst == 0 else max(0.0, 1.0 - sse / sst)
    sigma = math.sqrt(sse / (n - 2))
    amounts = [spend[d] for d in days]
    return Curve(
        channel=channel,
        a=math.exp(ln_a),
        b=b,
        sigma=sigma,
        r2=r2,
        days=n,
        first_day=days[0],
        last_day=days[-1],
        min_daily_minor=min(amounts),
        max_daily_minor=max(amounts),
        notes=notes,
    )


def _per_day(curve: Curve, daily_minor: float, scale: float) -> float:
    value: float = curve.a * daily_minor**curve.b * scale - 1.0
    return max(0.0, value)


def forecast(curve: Curve, total_minor: int, days: int) -> Forecast:
    """The count ``total_minor`` spent evenly over ``days`` would bring, with its range."""
    if total_minor <= 0:
        return Forecast(0, 0, 0, ["No spend, so nothing is forecast."])
    daily = total_minor / days
    spread = math.exp(Z80 * curve.sigma)
    notes = []
    if daily > curve.max_daily_minor * STRETCH:
        notes.append(
            "This is more a day than the channel has spent before; the forecast is a stretch."
        )
    elif daily < curve.min_daily_minor / STRETCH:
        notes.append("This is less a day than the channel has spent before.")
    return Forecast(
        mid=round(_per_day(curve, daily, 1.0) * days),
        low=round(_per_day(curve, daily, 1.0 / spread) * days),
        high=round(_per_day(curve, daily, spread) * days),
        notes=notes,
    )
