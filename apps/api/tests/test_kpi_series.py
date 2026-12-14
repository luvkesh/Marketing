from datetime import date
from itertools import pairwise

import pytest

from mos.measurement.series import MAX_POINTS, TooManyPointsError, bucket_of, buckets


def test_weeks_run_monday_to_sunday() -> None:
    # 1 November 2026 is a Sunday: its week started on Monday 26 October.
    assert bucket_of("week", date(2026, 11, 1)) == (date(2026, 10, 26), date(2026, 11, 1))
    assert bucket_of("week", date(2026, 11, 2)) == (date(2026, 11, 2), date(2026, 11, 8))


def test_months_are_whole_including_february_and_december() -> None:
    assert bucket_of("month", date(2028, 2, 15)) == (date(2028, 2, 1), date(2028, 2, 29))
    assert bucket_of("month", date(2027, 2, 1)) == (date(2027, 2, 1), date(2027, 2, 28))
    assert buckets("month", date(2026, 12, 31), date(2027, 1, 1)) == [
        (date(2026, 12, 1), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 31)),
    ]


def test_buckets_cover_the_period_without_gaps() -> None:
    days = buckets("day", date(2026, 2, 27), date(2026, 3, 2))
    assert [d for d, _ in days] == [
        date(2026, 2, 27),
        date(2026, 2, 28),
        date(2026, 3, 1),
        date(2026, 3, 2),
    ]
    weeks = buckets("week", date(2026, 11, 4), date(2026, 11, 20))
    assert weeks[0][0] == date(2026, 11, 2)
    assert weeks[-1][1] == date(2026, 11, 22)
    assert all((b[0] - a[1]).days == 1 for a, b in pairwise(weeks))
    assert buckets("week", date(2026, 11, 3), date(2026, 11, 3)) == [
        (date(2026, 11, 2), date(2026, 11, 8))
    ]


def test_too_many_points_are_refused() -> None:
    start = date(2026, 1, 1)
    assert len(buckets("day", start, date(2026, 4, 30))) == MAX_POINTS
    with pytest.raises(TooManyPointsError):
        buckets("day", start, date(2026, 5, 1))
    with pytest.raises(ValueError, match="before"):
        buckets("day", start, date(2025, 12, 31))
