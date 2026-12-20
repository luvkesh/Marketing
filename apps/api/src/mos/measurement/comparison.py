"""One number now against the same number in the period before (results overview, money
comparisons), method ``compare@1``.

The change is in percent, one decimal, computed in code from the two ``MetricValue``s the
engine gave: never by a model. It is unavailable with the reason when either period has no
value (missing is not zero) or the period before was zero (nothing to divide by), and when
the two are in different currencies or units. ``direction`` comes from the KPI registry so a
reader can tell a good move from a bad one; a ``target_range`` KPI has no better direction.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final, Literal

from mos.measurement.values import MetricValue

METHOD: Final = "compare@1"
Direction = Literal["higher_is_better", "lower_is_better", "target_range"]
Movement = Literal["up", "down", "flat", "unknown"]


@dataclass(frozen=True)
class Periods:
    """``days`` full days ending ``last``, and the same number of days just before."""

    days: int
    first: date
    last: date

    @property
    def before_first(self) -> date:
        return self.first - timedelta(days=self.days)

    @property
    def before_last(self) -> date:
        return self.first - timedelta(days=1)


def periods(days: int, last: date) -> Periods:
    if days < 1:
        raise ValueError("days is at least 1")
    return Periods(days, last - timedelta(days=days - 1), last)


@dataclass(frozen=True)
class Change:
    value: MetricValue
    movement: Movement
    # True when the move is the KPI's better direction, False when worse, None when it has
    # none, nothing moved, or the change is unavailable.
    better: bool | None


def change(now: MetricValue, before: MetricValue, direction: Direction) -> Change:
    """The percent change from ``before`` to ``now`` as a calculated ``MetricValue``."""
    context = {
        "method": METHOD,
        "compared_with": _span(before),
        "kpi": f"{now.kpi}@{now.version}",
    }

    def none(reason: str) -> Change:
        out = MetricValue(
            kpi=f"{now.kpi}_change",
            version=1,
            status="unavailable",
            value=None,
            unit="percent",
            classification="unavailable",
            reason=reason,
            context=context,
            period=now.period,
            data_realm=now.data_realm,
        )
        return Change(out, "unknown", None)

    if now.status != "ok" or now.value is None:
        return none("This period has no value, so there is nothing to compare.")
    if before.status != "ok" or before.value is None:
        return none("The period before has no value, so there is nothing to compare with.")
    if now.currency != before.currency or now.unit != before.unit:
        return none("The two periods are in different currencies or units.")
    old, new = Decimal(before.value), Decimal(now.value)
    if old == 0:
        return none("The period before was zero, so a change in percent cannot be given.")
    pct = ((new - old) * 100 / abs(old)).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
    movement: Movement = "up" if pct > 0 else "down" if pct < 0 else "flat"
    better: bool | None = None
    if movement != "flat" and direction != "target_range":
        better = (movement == "up") == (direction == "higher_is_better")
    out = MetricValue(
        kpi=f"{now.kpi}_change",
        version=1,
        status="ok",
        value=format(pct, "f"),
        unit="percent",
        classification="calculated",
        context=context,
        period=now.period,
        data_realm=now.data_realm,
        provisional=now.provisional or before.provisional,
    )
    if out.provisional:
        out.notes.append("A period may still change: a source can still correct it.")
    return Change(out, movement, better)


def _span(value: MetricValue) -> str:
    if value.period is None:
        return "the period before"
    first, last = value.period
    return f"{first.isoformat()}..{last.isoformat()}"
