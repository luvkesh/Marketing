"""The windows a budget's limit applies to (backlog 7.1.1).

A budget of period ``month`` is a limit for each calendar month in its time zone, ``total``
one limit for every day from its first to its last. Windows are whole days, end excluded,
and never reach outside the budget's own days. Reservations (7.1.2) count what may be spent
in each window a spend's days fall in.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, order=True)
class Window:
    start: date
    end: date  # excluded

    @property
    def days(self) -> int:
        return (self.end - self.start).days


def check_time_zone(name: str) -> str:
    """An IANA zone name the system knows (``Asia/Kolkata``), or ValueError."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {name!r}") from None
    return name


def _calendar(period: str, day: date) -> Window:
    if period == "day":
        return Window(day, day + timedelta(days=1))
    if period == "week":
        start = day - timedelta(days=day.weekday())
        return Window(start, start + timedelta(days=7))
    if period == "month":
        start = day.replace(day=1)
        return Window(start, _add_months(start, 1))
    if period == "quarter":
        start = date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
        return Window(start, _add_months(start, 3))
    if period == "year":
        return Window(date(day.year, 1, 1), date(day.year + 1, 1, 1))
    raise ValueError(f"not a calendar period: {period!r}")


def _add_months(start: date, months: int) -> date:
    index = start.year * 12 + start.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def containing(period: str, starts_on: date, ends_on: date | None, day: date) -> Window | None:
    """The window of ``day``, cut to the budget's days; None when the day is outside them."""
    if day < starts_on or (ends_on is not None and day > ends_on):
        return None
    last = None if ends_on is None else ends_on + timedelta(days=1)
    if period == "total":
        if last is None:
            raise ValueError("a total budget has a last day")
        return Window(starts_on, last)
    w = _calendar(period, day)
    return Window(max(w.start, starts_on), w.end if last is None else min(w.end, last))


def overlapping(
    period: str, starts_on: date, ends_on: date | None, start: date, end: date
) -> Iterator[Window]:
    """Every window that shares a day with ``[start, end)``, in order."""
    day = max(start, starts_on)
    while day < end:
        w = containing(period, starts_on, ends_on, day)
        if w is None:
            return
        yield w
        day = w.end
