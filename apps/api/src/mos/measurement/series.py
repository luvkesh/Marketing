"""Calendar buckets for KPI trends (backlog 2.6.6).

A trend computes the KPI once per bucket with the same engine as a single calculation, so
each point follows the registry rules (ratio of sums, missing is never zero). Buckets are
whole calendar units: a week runs Monday to Sunday and a month from its first day to its
last, so the first and last points are never partial periods that would look like a drop.
"""

from datetime import date, timedelta
from typing import Literal

Granularity = Literal["day", "week", "month"]
MAX_POINTS = 120


class TooManyPointsError(ValueError):
    pass


def _month_end(day: date) -> date:
    first_of_next = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    return first_of_next - timedelta(days=1)


def bucket_of(granularity: Granularity, day: date) -> tuple[date, date]:
    """The whole calendar bucket that contains ``day``."""
    if granularity == "day":
        return day, day
    if granularity == "week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    start = day.replace(day=1)
    return start, _month_end(start)


def buckets(granularity: Granularity, start: date, end: date) -> list[tuple[date, date]]:
    """Every bucket from the one holding ``start`` to the one holding ``end``, in order.

    Raises ``TooManyPointsError`` past ``MAX_POINTS`` so one request cannot ask for years of
    daily points.
    """
    if end < start:
        raise ValueError("end is before start")
    out: list[tuple[date, date]] = []
    first, last = bucket_of(granularity, start), bucket_of(granularity, end)
    current = first
    while True:
        out.append(current)
        if len(out) > MAX_POINTS:
            raise TooManyPointsError(
                f"more than {MAX_POINTS} points; choose a coarser granularity or a shorter period"
            )
        if current == last:
            return out
        current = bucket_of(granularity, current[1] + timedelta(days=1))
