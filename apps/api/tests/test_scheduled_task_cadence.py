"""When a scheduled task runs next (``mos.scheduled_tasks.cadence``): daily, weekly and
monthly at a wall-clock time in the task's time zone, correct across daylight saving
changes, and the whole week or month a results report covers."""

from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from mos.scheduled_tasks.cadence import (
    InvalidTimezoneError,
    Schedule,
    describe,
    last_full_period,
    local_date,
    next_run,
)

KOLKATA = "Asia/Kolkata"
NEW_YORK = "America/New_York"
LONDON = "Europe/London"


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def local(zone: str, year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(zone))


def test_daily_runs_later_today_or_tomorrow_at_the_local_time() -> None:
    nine = Schedule("daily", time(9), KOLKATA)
    # 08:00 in Kolkata (02:30 UTC): today at 09:00 local, 03:30 UTC.
    assert next_run(nine, utc(2026, 12, 17, 2, 30)) == utc(2026, 12, 17, 3, 30)
    # Exactly at the time: strictly after, so tomorrow.
    assert next_run(nine, utc(2026, 12, 17, 3, 30)) == utc(2026, 12, 18, 3, 30)
    # 23:00 UTC is already the next day in Kolkata (04:30): that day at 09:00.
    assert next_run(nine, utc(2026, 12, 17, 23, 0)) == utc(2026, 12, 18, 3, 30)


def test_weekly_runs_on_its_weekday() -> None:
    monday = Schedule("weekly", time(9, 15), KOLKATA, weekday=1)
    # Thursday 17 December 2026 → Monday 21 December.
    assert next_run(monday, utc(2026, 12, 17, 12)) == local(KOLKATA, 2026, 12, 21, 9, 15)
    # On the Monday before the time: that day; after it: a week on.
    assert next_run(monday, local(KOLKATA, 2026, 12, 21, 9)) == local(KOLKATA, 2026, 12, 21, 9, 15)
    assert next_run(monday, local(KOLKATA, 2026, 12, 21, 10)) == local(KOLKATA, 2026, 12, 28, 9, 15)
    sunday = Schedule("weekly", time(18), KOLKATA, weekday=7)
    assert next_run(sunday, utc(2026, 12, 17)) == local(KOLKATA, 2026, 12, 20, 18)


def test_monthly_runs_on_its_day_and_never_skips_a_month() -> None:
    first = Schedule("monthly", time(8), KOLKATA, day_of_month=1)
    assert next_run(first, utc(2026, 12, 17)) == local(KOLKATA, 2027, 1, 1, 8)
    last = Schedule("monthly", time(8), KOLKATA, day_of_month=28)
    # Every month has a 28th, February too.
    after = utc(2027, 1, 28, 12)
    found = []
    for _ in range(13):
        after = next_run(last, after)
        found.append(after.astimezone(ZoneInfo(KOLKATA)).date())
    assert found == [date(2027 + (m // 12), m % 12 + 1, 28) for m in range(1, 14)]


def test_daylight_saving_keeps_the_wall_clock_time() -> None:
    nine = Schedule("daily", time(9), NEW_YORK)
    # 9:00 EST is 14:00 UTC; after the clocks go forward (8 March 2026) 9:00 EDT is 13:00.
    assert next_run(nine, utc(2026, 3, 7, 15)) == utc(2026, 3, 8, 13)
    assert next_run(nine, utc(2026, 3, 6, 15)) == utc(2026, 3, 7, 14)
    # Back again on 1 November 2026.
    assert next_run(nine, utc(2026, 10, 31, 14)) == utc(2026, 11, 1, 14)
    assert next_run(nine, utc(2026, 10, 30, 14)) == utc(2026, 10, 31, 13)
    weekly = Schedule("weekly", time(9), LONDON, weekday=7)
    # Sunday 29 March 2026: BST starts at 01:00 UTC; 09:00 BST is 08:00 UTC.
    assert next_run(weekly, utc(2026, 3, 23)) == utc(2026, 3, 29, 8)
    assert next_run(weekly, utc(2026, 3, 29, 8)) == utc(2026, 4, 5, 8)


def test_a_time_the_clocks_skip_or_repeat_runs_once() -> None:
    # 02:30 does not exist in New York on 8 March 2026 (02:00 → 03:00): it runs at 03:30 EDT.
    skipped = Schedule("daily", time(2, 30), NEW_YORK)
    on_the_day = next_run(skipped, utc(2026, 3, 8, 5))
    assert on_the_day == utc(2026, 3, 8, 7, 30)
    assert on_the_day.astimezone(ZoneInfo(NEW_YORK)).hour == 3
    assert next_run(skipped, on_the_day) == utc(2026, 3, 9, 6, 30)
    # 01:30 happens twice on 1 November 2026: it runs at the first (EDT), once.
    repeated = Schedule("daily", time(1, 30), NEW_YORK)
    first = next_run(repeated, utc(2026, 11, 1, 4))
    assert first == utc(2026, 11, 1, 5, 30)
    assert next_run(repeated, first) == utc(2026, 11, 2, 6, 30)


def test_one_run_per_day_over_a_year_across_both_changes() -> None:
    for zone in (NEW_YORK, LONDON, KOLKATA, "Australia/Sydney"):
        schedule = Schedule("daily", time(2, 30), zone)
        at = utc(2026, 1, 1)
        days = []
        for _ in range(365):
            nxt = next_run(schedule, at)
            assert nxt > at
            assert nxt - at <= timedelta(hours=25)
            at = nxt
            days.append(nxt.astimezone(ZoneInfo(zone)).date())
        assert len(set(days)) == 365
        assert all(b - a == timedelta(days=1) for a, b in pairwise(days))


def test_schedules_are_checked() -> None:
    with pytest.raises(InvalidTimezoneError):
        Schedule("daily", time(9), "Mars/Olympus")
    with pytest.raises(ValueError, match="weekday"):
        Schedule("weekly", time(9), KOLKATA)
    with pytest.raises(ValueError, match="weekday"):
        Schedule("daily", time(9), KOLKATA, weekday=1)
    with pytest.raises(ValueError, match="weekday"):
        Schedule("weekly", time(9), KOLKATA, weekday=8)
    with pytest.raises(ValueError, match="day of month"):
        Schedule("monthly", time(9), KOLKATA, day_of_month=29)
    with pytest.raises(ValueError, match="day of month"):
        Schedule("monthly", time(9), KOLKATA)
    with pytest.raises(ValueError, match="offset"):
        Schedule("daily", time(9, tzinfo=UTC), KOLKATA)
    with pytest.raises(ValueError, match="aware"):
        next_run(Schedule("daily", time(9), KOLKATA), datetime(2026, 1, 1))


def test_the_period_a_report_covers() -> None:
    # Monday 21 December 2026: the week of 14 to 20 December.
    assert last_full_period("week", date(2026, 12, 21)) == (date(2026, 12, 14), date(2026, 12, 20))
    # On a Sunday the week is not over: the one before.
    assert last_full_period("week", date(2026, 12, 20)) == (date(2026, 12, 7), date(2026, 12, 13))
    assert last_full_period("month", date(2026, 12, 1)) == (date(2026, 11, 1), date(2026, 11, 30))
    assert last_full_period("month", date(2027, 3, 15)) == (date(2027, 2, 1), date(2027, 2, 28))
    assert last_full_period("month", date(2027, 1, 31)) == (date(2026, 12, 1), date(2026, 12, 31))
    # The day is the task's local day: 21:00 UTC Sunday is already Monday in Kolkata.
    assert local_date(utc(2026, 12, 20, 21), KOLKATA) == date(2026, 12, 21)


def test_schedules_in_words() -> None:
    assert describe(Schedule("daily", time(9), KOLKATA)) == "every day at 09:00 (Asia/Kolkata)"
    assert describe(Schedule("weekly", time(9, 30), LONDON, weekday=1)) == (
        "every Monday at 09:30 (Europe/London)"
    )
    assert describe(Schedule("monthly", time(7), KOLKATA, day_of_month=3)) == (
        "on day 3 of every month at 07:00 (Asia/Kolkata)"
    )
