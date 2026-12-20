"""Budget pacing: how fast a budget's current window is being used, and the day it runs
out if spending goes on at the same daily rate.

A straight-line forecast in integer arithmetic, never a measured number: what was used so
far, divided by the days gone (today included), carried forward. It says nothing when
nothing is used yet or the window has not started, rather than guess from no days.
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
    """Used so far for each day gone, rounded down."""
    runs_out_on: date | None
    """The day the limit is reached at this rate, when that is before the window's last."""
    projected_used_minor: int | None
    """What is used by the window's last day at this rate."""


def pace(*, start: date, end: date, limit_minor: int, used_minor: int, today: date) -> Pace:
    """``end`` is excluded, as in a budget window."""
    days_total = (end - start).days
    days_elapsed = min(max((today - start).days + 1, 0), days_total)
    used = max(used_minor, 0)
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
        return out("spent", used // days_elapsed if days_elapsed else None)
    if days_elapsed == 0:
        return out("not_started")
    if used == 0:
        return out("nothing_used")
    rate = used // days_elapsed
    projected = used * days_total // days_elapsed
    # Days from today until the rest is used: ceil(remaining / (used / days_elapsed)).
    remaining = limit_minor - used
    days_left = -(-remaining * days_elapsed // used)
    last_day = end - timedelta(days=1)
    if days_left > (last_day - today).days:
        # Lasts past the window's end. Never build that date: at a slow rate it can be
        # millions of days ahead, past the last date Python can hold (OverflowError).
        return out("on_track", rate, None, projected)
    runs_out_on = today + timedelta(days=days_left)
    if runs_out_on < last_day or (runs_out_on == last_day and projected > limit_minor):
        return out("runs_out_early", rate, runs_out_on, projected)
    return out("on_track", rate, None, projected)
