"""Budget pacing: how fast a budget's current window is being used, and the day it runs
out if spending goes on at the same daily rate.

A straight-line forecast in integer arithmetic, never a measured number: what was used so
far, divided by the days gone (today included), carried forward. It says nothing when
nothing is used yet or the window has not started, rather than guess from no days.

Money set aside for days still to come is not a rate. A campaign launched today holds the
most it can spend up to its last day; read as one day's spending, a month of it looked
"spent by tomorrow". So that part (``ahead_minor``, from ``ledger.Use``) is counted once,
in full, and only the rest is carried forward: spending the platforms report beyond what
was set aside, and money set aside for days already gone. When all that is used is set
aside for later days there is no rate at all, and what is used now is what is used on the
window's last day.

Nor is money held for an action that has not reported spending (``spent_minor``, what the
platforms reported in the window): a hold for one day's spend, spread over the days gone,
read as a daily rate it never was. Only reported spend is carried forward; held money
beyond it counts once.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

THRESHOLDS = (100, 80, 50)

Status = Literal["not_started", "nothing_used", "on_track", "runs_out_early", "spent"]


@dataclass(frozen=True)
class Pace:
    status: Status
    days_total: int
    days_elapsed: int
    """Days of the window gone, today included."""
    used_percent: int
    """Whole percent of the limit used, rounded down (above 100 once past the limit)."""
    threshold: int | None
    """The highest of 50, 80 and 100 percent the use has reached."""
    daily_rate_minor: int | None
    """Used so far for each day gone, rounded down, without what is set aside for days
    still to come. None when there is nothing to read a rate from."""
    runs_out_on: date | None
    """The day the limit is reached at this rate, when that is before the window's last."""
    projected_used_minor: int | None
    """What is used by the window's last day at this rate."""


def pace(
    *,
    start: date,
    end: date,
    limit_minor: int,
    used_minor: int,
    today: date,
    ahead_minor: int = 0,
    spent_minor: int | None = None,
) -> Pace:
    """``end`` is excluded, as in a budget window. ``ahead_minor`` is the part of
    ``used_minor`` set aside for days still to come; ``spent_minor``, when given, what the
    platforms reported spending in the window: no more than that is read as a rate."""
    days_total = (end - start).days
    days_elapsed = min(max((today - start).days + 1, 0), days_total)
    used = max(used_minor, 0)
    ahead = min(max(ahead_minor, 0), used)
    gone = used - ahead
    if spent_minor is not None:
        # Held money nobody has reported spending is counted once, like ``ahead``.
        gone = min(gone, max(spent_minor, 0))
        ahead = used - gone
    percent = used * 100 // limit_minor if limit_minor > 0 else (100 if used else 0)
    threshold = next((t for t in THRESHOLDS if percent >= t), None)

    def out(
        status: Status,
        rate: int | None = None,
        runs_out_on: date | None = None,
        projected: int | None = None,
    ) -> Pace:
        return Pace(
            status, days_total, days_elapsed, percent, threshold, rate, runs_out_on, projected
        )

    if used >= limit_minor and used > 0:
        return out("spent", gone // days_elapsed if days_elapsed and gone else None)
    if days_elapsed == 0:
        return out("not_started")
    if used == 0:
        return out("nothing_used")
    if gone == 0:
        # All of it is set aside for later days: nothing grows by the day.
        return out("on_track", None, None, used)
    rate = gone // days_elapsed
    projected = ahead + gone * days_total // days_elapsed
    # Days from today until the rest is used: ceil(remaining / (gone / days_elapsed)).
    remaining = limit_minor - used
    days_left = -(-remaining * days_elapsed // gone)
    last_day = end - timedelta(days=1)
    if days_left > (last_day - today).days:
        # Lasts past the window's end. Never build that date: at a slow rate it can be
        # millions of days ahead, past the last date Python can hold (OverflowError).
        return out("on_track", rate, None, projected)
    runs_out_on = today + timedelta(days=days_left)
    if runs_out_on < last_day or (runs_out_on == last_day and projected > limit_minor):
        return out("runs_out_early", rate, runs_out_on, projected)
    return out("on_track", rate, None, projected)
