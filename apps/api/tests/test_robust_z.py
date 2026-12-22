"""``robust_z@1`` (backlog 8.3.1): the modified z-score of Iglewicz and Hoaglin over a
weekday or trailing baseline; missing days are left out, never zero."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest

from mos.measurement import robust_z

DAY = date(2026, 11, 30)  # a Monday


def trailing(values: Sequence[int | None], day: date = DAY) -> dict[date, Decimal | None]:
    """The values for the days before ``day``, the last one being the day before."""
    n = len(values)
    return {
        day - timedelta(days=n - i): None if v is None else Decimal(v) for i, v in enumerate(values)
    }


def test_median_and_its_refusal() -> None:
    assert robust_z.median([Decimal(3), Decimal(1), Decimal(2)]) == 2
    assert robust_z.median([Decimal(4), Decimal(1), Decimal(2), Decimal(3)]) == Decimal("2.5")
    with pytest.raises(ValueError, match="undefined"):
        robust_z.median([])


def test_worked_example_matches_the_modified_z_score() -> None:
    # 14 trailing days: median 11, absolute deviations median 1, so MAD = 1.
    values = [10, 12, 11, 13, 9, 10, 12, 11, 10, 11, 12, 13, 9, 11]
    result = robust_z.check(trailing(values), DAY, Decimal(20))
    assert result.status == "ok"
    assert result.baseline is not None
    assert (result.baseline.mode, len(result.baseline.values)) == ("trailing", 14)
    assert (result.median, result.spread_kind) == (Decimal(11), "mad")
    # Iglewicz and Hoaglin: M = 0.6745 (x - median) / MAD = 0.6745 * 9 = 6.0705; with the
    # exact 1 / 1.4826 scale it is 9 / 1.4826 = 6.0704...
    assert result.score == Decimal("6.0704")
    assert abs(Decimal("0.6745") * 9 - result.score) < Decimal("0.001")
    assert (result.anomaly, result.direction) == (True, "up")
    assert result.expected_low == Decimal(11) - Decimal("3.5") * Decimal("1.4826")
    assert result.expected_high == Decimal("16.18910")
    # Inside the range is not unusual.
    calm = robust_z.check(trailing(values), DAY, Decimal(14))
    assert (calm.anomaly, calm.direction, calm.score) == (False, None, Decimal("2.0235"))
    drop = robust_z.check(trailing(values), DAY, Decimal(2))
    assert (drop.anomaly, drop.direction) == (True, "down")


def test_missing_days_are_left_out_never_zero() -> None:
    # 13 values and 15 missing days in the trailing 28: thin history, not 28 values.
    values: list[int | None] = [100 if i % 2 else None for i in range(28)]
    values[-1] = None
    assert sum(v is not None for v in values) == 14 - 1
    thin = robust_z.check(trailing(values), DAY, Decimal(100))
    assert thin.status == "unavailable"
    assert thin.reason == (
        "thin history: 13 of the 28 days before 2026-11-30 have a value; at least 14 are needed"
    )
    # With 14 values the gaps are still left out: had they been zeros the median would be
    # 0 and a normal day of about 100 would be an anomaly.
    gappy: list[int | None] = [None if i % 2 else 100 + (i % 5) for i in range(28)]
    ok = robust_z.check(trailing(gappy), DAY, Decimal(102))
    assert ok.status == "ok"
    assert ok.baseline is not None
    assert len(ok.baseline.values) == 14
    assert ok.median is not None
    assert ok.median >= 100
    assert not ok.anomaly
    # No value on the day itself is unavailable, never a drop to zero.
    none = robust_z.check(trailing(gappy), DAY, None)
    assert (none.status, none.reason, none.anomaly) == (
        "unavailable",
        "no value for 2026-11-30",
        False,
    )


def test_weekday_baseline_when_eight_weeks_exist() -> None:
    # Mondays are busy (500), other days quiet (100): with 8 weeks a Monday of 500 is normal
    # and one of 100 is a drop; with the trailing baseline a Monday of 500 is unusual.
    history: dict[date, Decimal | None] = {}
    for k in range(1, 57):
        d = DAY - timedelta(days=k)
        history[d] = Decimal(500 + k % 3) if d.weekday() == 0 else Decimal(100 + k % 4)
    busy = robust_z.check(history, DAY, Decimal(501))
    assert busy.baseline is not None
    assert (busy.baseline.mode, len(busy.baseline.days)) == ("weekday", 8)
    assert not busy.anomaly
    quiet = robust_z.check(history, DAY, Decimal(100))
    assert (quiet.anomaly, quiet.direction) == (True, "down")
    # One Monday missing: back to the trailing 28 days, where 501 stands out.
    del history[DAY - timedelta(days=21)]
    fallback = robust_z.check(history, DAY, Decimal(501))
    assert fallback.baseline is not None
    assert fallback.baseline.mode == "trailing"
    assert fallback.anomaly


def test_zero_mad_uses_mean_absolute_deviation_and_constant_history_has_no_score() -> None:
    mostly = [100] * 10 + [110, 90, 120, 80]
    r = robust_z.check(trailing(mostly), DAY, Decimal(160))
    # MAD is 0 (most values are 100); mean AD = 60 / 14, scaled by 1.2533.
    assert r.spread_kind == "mean_ad"
    assert r.spread == Decimal("1.2533") * (Decimal(60) / 14)
    assert r.anomaly
    flat = trailing([100] * 20)
    same = robust_z.check(flat, DAY, Decimal(100))
    assert (same.status, same.anomaly, same.score) == ("ok", False, Decimal(0))
    other = robust_z.check(flat, DAY, Decimal(101))
    assert other.status == "unavailable"
    assert other.reason == "the baseline is constant (100), so no robust score exists"


def test_days_after_the_checked_day_are_ignored() -> None:
    history = trailing([10, 12, 11, 13, 9, 10, 12, 11, 10, 11, 12, 13, 9, 11])
    with_future = {**history, DAY + timedelta(days=1): Decimal(10_000)}
    assert robust_z.check(with_future, DAY, Decimal(20)) == robust_z.check(
        history, DAY, Decimal(20)
    )


def test_a_floor_trims_the_range_shown_but_not_the_score() -> None:
    # A cost per click: the low end would be below zero, which a cost never is.
    values = [1, 30, 2, 28, 3, 29, 1, 30, 2, 28, 3, 29, 1, 30]
    free = robust_z.check(trailing(values), DAY, Decimal(36))
    floored = robust_z.check(trailing(values), DAY, Decimal(36), floor=Decimal(0))
    assert free.expected_low is not None
    assert free.expected_low < 0
    assert floored.expected_low == 0
    assert (floored.score, floored.expected_high) == (free.score, free.expected_high)


def test_only_kpis_that_are_never_negative_have_a_floor() -> None:
    from mos.measurement.anomalies import floor_of, shown_low
    from mos.measurement.registry import registry

    reg = registry()

    def of(key: str) -> Decimal | None:
        found = reg.get(key)
        assert found is not None
        return floor_of(found)

    assert [of("cpc"), of("ctr"), of("impressions")] == [Decimal(0)] * 3
    assert of("contribution_after_ad_spend") is None  # margin less spend can be below zero
    assert of("contribution_margin") is None
    assert of("net_sentiment") is None
    # A range stored before the floor existed is shown from zero.
    assert shown_low(reg.get("cpc"), Decimal("-0.45")) == 0
    assert shown_low(reg.get("contribution_margin"), Decimal("-5")) == Decimal("-5")
