"""When a scheduled task runs next, and which period a report covers. Pure functions.

A time of day is wall-clock time in the task's IANA time zone, so a task set for 09:00 runs
at 09:00 local time on both sides of a daylight saving change. A time that does not exist on
the day the clocks go forward (02:30 when 02:00 jumps to 03:00) runs at the same distance
past the change (03:30); a time that occurs twice when they go back runs at the first.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Cadence = Literal["daily", "weekly", "monthly"]
CADENCES: tuple[Cadence, ...] = ("daily", "weekly", "monthly")
ReportPeriod = Literal["week", "month"]
# Every month has these days, so a monthly task never skips a month.
LAST_DAY_OF_MONTH = 28
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class InvalidTimezoneError(ValueError):
    pass


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise InvalidTimezoneError(f"unknown time zone {name!r}") from None


@dataclass(frozen=True)
class Schedule:
    cadence: Cadence
    time_of_day: time
    timezone: str
    # ISO weekday, 1 = Monday ... 7 = Sunday (weekly only).
    weekday: int | None = None
    # 1 to 28 (monthly only).
    day_of_month: int | None = None

    def __post_init__(self) -> None:
        zone(self.timezone)
        if self.time_of_day.tzinfo is not None:
            raise ValueError("the time of day is wall-clock time, without an offset")
        if self.cadence not in CADENCES:
            raise ValueError(f"unknown cadence {self.cadence!r}")
        if (self.cadence == "weekly") != (self.weekday is not None):
            raise ValueError("a weekly task, and only a weekly task, names its weekday")
        if self.weekday is not None and not 1 <= self.weekday <= 7:
            raise ValueError("the weekday is 1 (Monday) to 7 (Sunday)")
        if (self.cadence == "monthly") != (self.day_of_month is not None):
            raise ValueError("a monthly task, and only a monthly task, names its day of month")
        if self.day_of_month is not None and not 1 <= self.day_of_month <= LAST_DAY_OF_MONTH:
            raise ValueError(f"the day of month is 1 to {LAST_DAY_OF_MONTH}")


def _instant(day: date, at: time, tz: ZoneInfo) -> datetime:
    # fold=0: the first of two times when the clocks go back; for a time the clocks skip,
    # the offset before the change, which lands as far past the change as the time was.
    local = datetime.combine(day, at.replace(tzinfo=None, fold=0)).replace(tzinfo=tz)
    return local.astimezone(UTC)


def _first_day_on_or_after(schedule: Schedule, day: date) -> date:
    if schedule.cadence == "daily":
        return day
    if schedule.cadence == "weekly":
        assert schedule.weekday is not None  # noqa: S101 (checked in Schedule)
        return day + timedelta(days=(schedule.weekday - day.isoweekday()) % 7)
    assert schedule.day_of_month is not None  # noqa: S101 (checked in Schedule)
    if day.day <= schedule.day_of_month:
        return day.replace(day=schedule.day_of_month)
    following = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return following.replace(day=schedule.day_of_month)


def _day_after(schedule: Schedule, day: date) -> date:
    return _first_day_on_or_after(schedule, day + timedelta(days=1))


def next_run(schedule: Schedule, after: datetime) -> datetime:
    """The first time the task runs strictly after ``after`` (an aware instant), in UTC."""
    if after.tzinfo is None:
        raise ValueError("after must be an aware datetime")
    tz = zone(schedule.timezone)
    day = _first_day_on_or_after(schedule, after.astimezone(tz).date() - timedelta(days=1))
    while True:
        at = _instant(day, schedule.time_of_day, tz)
        if at > after:
            return at
        day = _day_after(schedule, day)


def local_date(instant: datetime, timezone: str) -> date:
    return instant.astimezone(zone(timezone)).date()


def last_full_period(period: ReportPeriod, today: date) -> tuple[date, date]:
    """The last whole week (Monday to Sunday) or calendar month before ``today``."""
    if period == "week":
        end = today - timedelta(days=today.isoweekday())
        return end - timedelta(days=6), end
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


def describe(schedule: Schedule) -> str:
    """In words: "every Monday at 09:00 (Asia/Kolkata)"."""
    at = f"{schedule.time_of_day:%H:%M} ({schedule.timezone})"
    if schedule.cadence == "daily":
        return f"every day at {at}"
    if schedule.cadence == "weekly":
        assert schedule.weekday is not None  # noqa: S101 (checked in Schedule)
        return f"every {WEEKDAYS[schedule.weekday - 1]} at {at}"
    return f"on day {schedule.day_of_month} of every month at {at}"
