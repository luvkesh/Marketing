"""Budget pacing: a straight-line forecast in whole numbers."""

from datetime import date
from typing import TypedDict

from mos.budget.pacing import pace


class Window(TypedDict):
    start: date
    end: date


JAN: Window = {"start": date(2027, 1, 1), "end": date(2027, 2, 1)}


def test_a_budget_used_too_fast_names_the_day_it_runs_out() -> None:
    # 60,000 of 100,000 in 10 days: 6,000 a day, the other 40,000 lasts 7 more days.
    p = pace(**JAN, limit_minor=100_000, used_minor=60_000, today=date(2027, 1, 10))
    assert p.status == "runs_out_early"
    assert (p.days_total, p.days_elapsed) == (31, 10)
    assert p.daily_rate_minor == 6_000
    assert p.runs_out_on == date(2027, 1, 17)
    assert p.projected_used_minor == 186_000
    assert (p.used_percent, p.threshold) == (60, 50)


def test_a_budget_on_track_names_no_day() -> None:
    p = pace(**JAN, limit_minor=100_000, used_minor=30_000, today=date(2027, 1, 10))
    assert p.status == "on_track"
    assert p.runs_out_on is None
    assert p.projected_used_minor == 93_000
    assert p.threshold is None


def test_exactly_on_pace_is_on_track() -> None:
    p = pace(**JAN, limit_minor=31_000, used_minor=10_000, today=date(2027, 1, 10))
    assert p.status == "on_track"
    assert p.projected_used_minor == 31_000


def test_nothing_used_and_not_started_give_no_forecast() -> None:
    nothing = pace(**JAN, limit_minor=100_000, used_minor=0, today=date(2027, 1, 10))
    assert (nothing.status, nothing.daily_rate_minor, nothing.projected_used_minor) == (
        "nothing_used",
        None,
        None,
    )
    early = pace(**JAN, limit_minor=100_000, used_minor=0, today=date(2026, 12, 20))
    assert (early.status, early.days_elapsed) == ("not_started", 0)


def test_a_hold_before_the_first_day_counts_toward_the_threshold_only() -> None:
    p = pace(**JAN, limit_minor=100_000, used_minor=80_000, today=date(2026, 12, 20))
    assert (p.status, p.threshold, p.runs_out_on) == ("not_started", 80, None)


def test_spent_and_past_the_limit() -> None:
    p = pace(**JAN, limit_minor=100_000, used_minor=125_000, today=date(2027, 1, 20))
    assert (p.status, p.used_percent, p.threshold, p.runs_out_on) == ("spent", 125, 100, None)


def test_thresholds() -> None:
    def at(used: int) -> int | None:
        return pace(**JAN, limit_minor=1_000, used_minor=used, today=date(2027, 1, 31)).threshold

    assert [at(499), at(500), at(799), at(800), at(999), at(1_000)] == [
        None,
        50,
        50,
        80,
        80,
        100,
    ]


def test_the_last_day_and_days_after_use_the_whole_window() -> None:
    p = pace(**JAN, limit_minor=100_000, used_minor=90_000, today=date(2027, 3, 1))
    assert (p.days_elapsed, p.status, p.projected_used_minor) == (31, "on_track", 90_000)


def test_a_one_day_budget() -> None:
    p = pace(
        start=date(2027, 1, 5),
        end=date(2027, 1, 6),
        limit_minor=1_000,
        used_minor=400,
        today=date(2027, 1, 5),
    )
    assert (p.status, p.days_total, p.projected_used_minor) == ("on_track", 1, 400)


def test_a_slow_start_on_a_large_budget_lasts_past_the_end_without_overflowing() -> None:
    # 22 of 50,000,000 in 19 days would last about 43 million days: past Python's last
    # date. It used to raise OverflowError, which failed every action holding the budget.
    p = pace(
        start=date(2026, 12, 1),
        end=date(2027, 1, 1),
        limit_minor=50_000_000,
        used_minor=22,
        today=date(2026, 12, 20),
    )
    assert p.status == "on_track"
    assert p.runs_out_on is None


def test_money_set_aside_at_launch_is_not_read_as_a_daily_rate() -> None:
    # A month-long campaign launched on the first day holds the most it can spend all month.
    # Read as one day's spending, that said "spent by tomorrow".
    p = pace(
        **JAN,
        limit_minor=5_000_000,
        used_minor=3_040_000,
        ahead_minor=3_040_000,
        today=date(2027, 1, 1),
    )
    assert (p.status, p.daily_rate_minor, p.runs_out_on) == ("on_track", None, None)
    # What is used now is what is used on the last day.
    assert p.projected_used_minor == 3_040_000
    assert (p.used_percent, p.threshold) == (60, 50)
    # Without the split, the same numbers still give the old alarm.
    old = pace(**JAN, limit_minor=5_000_000, used_minor=3_040_000, today=date(2027, 1, 1))
    assert (old.status, old.runs_out_on) == ("runs_out_early", date(2027, 1, 2))


def test_only_what_is_not_set_aside_for_later_days_is_carried_forward() -> None:
    # 30,000 set aside for the days to come, 20,000 gone in 10 days: 2,000 a day.
    slow = pace(
        **JAN, limit_minor=100_000, used_minor=50_000, ahead_minor=30_000, today=date(2027, 1, 10)
    )
    assert (slow.status, slow.daily_rate_minor, slow.runs_out_on) == ("on_track", 2_000, None)
    assert slow.projected_used_minor == 30_000 + 62_000
    # 40,000 gone in 10 days: the other 30,000 lasts 8 more days.
    fast = pace(
        **JAN, limit_minor=100_000, used_minor=70_000, ahead_minor=30_000, today=date(2027, 1, 10)
    )
    assert (fast.status, fast.daily_rate_minor) == ("runs_out_early", 4_000)
    assert fast.runs_out_on == date(2027, 1, 18)
    assert fast.projected_used_minor == 30_000 + 124_000


def test_set_aside_money_never_counts_for_more_than_what_is_used() -> None:
    p = pace(
        **JAN, limit_minor=100_000, used_minor=40_000, ahead_minor=90_000, today=date(2027, 1, 10)
    )
    assert (p.status, p.daily_rate_minor, p.projected_used_minor) == ("on_track", None, 40_000)
    full = pace(
        **JAN, limit_minor=100_000, used_minor=100_000, ahead_minor=100_000, today=date(2027, 1, 1)
    )
    assert (full.status, full.daily_rate_minor, full.threshold) == ("spent", None, 100)


def test_money_held_with_no_spend_reported_is_not_a_daily_rate() -> None:
    # 100,000.50 held on 22 Dec for spends of that day alone, nothing reported spent: no
    # rate spread over the 22 days gone, and what is used is what is used on the last day.
    dec: Window = {"start": date(2026, 12, 1), "end": date(2027, 1, 1)}
    p = pace(
        **dec,
        limit_minor=20_000_000,
        used_minor=10_000_050,
        today=date(2026, 12, 22),
        spent_minor=0,
    )
    assert (p.status, p.daily_rate_minor, p.projected_used_minor) == (
        "on_track",
        None,
        10_000_050,
    )
    # Only what the platforms reported is carried forward; the rest counts once.
    p = pace(
        **JAN, limit_minor=100_000, used_minor=60_000, today=date(2027, 1, 10), spent_minor=10_000
    )
    assert (p.daily_rate_minor, p.projected_used_minor) == (1_000, 50_000 + 31_000)
    # Reported spend above what is used past the part set aside changes nothing.
    same = pace(
        **JAN, limit_minor=100_000, used_minor=60_000, today=date(2027, 1, 10), spent_minor=90_000
    )
    assert same == pace(**JAN, limit_minor=100_000, used_minor=60_000, today=date(2027, 1, 10))


def test_the_rate_is_read_over_the_days_spend_is_reported_for() -> None:
    # tester-c #7: spend read up to 23 Dec, today the 24th. 3,923,796 over 23 days, not 24.
    dec: Window = {"start": date(2026, 12, 1), "end": date(2027, 1, 1)}
    p = pace(
        **dec,
        limit_minor=6_000_000,
        used_minor=3_923_796,
        spent_minor=3_923_796,
        spent_through=date(2026, 12, 23),
        today=date(2026, 12, 24),
    )
    assert p.days_elapsed == 24
    assert p.daily_rate_minor == 170_599
    assert p.projected_used_minor == 3_923_796 * 31 // 23
    # Without the last day read, the old reading: today counted as a day with no spend.
    old = pace(**dec, limit_minor=6_000_000, used_minor=3_923_796, today=date(2026, 12, 24))
    assert old.daily_rate_minor == 163_491


def test_the_day_it_runs_out_counts_on_from_the_last_day_read() -> None:
    # 60,000 by 9 Jan (read up to then), today the 10th: 6,667 a day, 40,000 left lasts
    # 6 days from the 9th, so the 15th, not the 17th.
    p = pace(
        **JAN,
        limit_minor=100_000,
        used_minor=60_000,
        spent_minor=60_000,
        spent_through=date(2027, 1, 9),
        today=date(2027, 1, 10),
    )
    assert (p.status, p.daily_rate_minor, p.runs_out_on) == (
        "runs_out_early",
        6_666,
        date(2027, 1, 15),
    )
    # Read long ago at that rate: the day is never one already gone.
    stale = pace(
        **JAN,
        limit_minor=100_000,
        used_minor=60_000,
        spent_minor=60_000,
        spent_through=date(2027, 1, 3),
        today=date(2027, 1, 10),
    )
    assert stale.runs_out_on == date(2027, 1, 10)
