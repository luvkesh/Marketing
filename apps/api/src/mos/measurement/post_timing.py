"""The hour of day a brand's own posts did best at (``best_time@1``).

For one channel and one data realm, the brand's verified posts of the trailing 180 days
that have an engagement rate by impressions (``er_impressions``, from the versioned
registry, computed in code by ``mos.measurement.posts``) are grouped by the hour they went
out, in the brand's time zone. The suggestion is the hour whose posts have the highest
median rate, and it is only made when the numbers can carry it:

- at least 12 posts on the channel have the number;
- an hour counts when at least 3 of them went out in it, and at least 2 hours count
  (one hour alone has nothing to be compared with);
- the best hour's median is above the median of the posts at every other time.

Otherwise there is no suggestion, with the reason in plain words. Each hour posts went
out in is listed with its count and median for a chart of the day; an hour with fewer
than 3 posts has no median (unavailable, with the reason). Nothing falls back to
a general "best time": this product has no measured source for one. Missing is never
zero: a post whose rate is unavailable is left out. A post younger than two days is left
out too, since its numbers are still arriving. Demo and live posts are never mixed (the
caller passes one realm's posts and the answer carries the realm).

It is a pattern in past results, not a tested cause: the posts differ in more than their
hour. The API says so with each suggestion. Nothing is stored; every value can be
computed again from the stored observations. The caller (publishing) says which posts are
verified and when they went out.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from statistics import median

from mos.measurement.registry import registry
from mos.measurement.values import MetricValue

METHOD = "best_time@1"
KPI = "er_impressions"
WINDOW_DAYS = 180
MIN_POSTS = 12
MIN_HOUR_POSTS = 3
MIN_HOURS = 2
# A post's numbers are still arriving for its first two days.
MIN_AGE_DAYS = 2
CAVEAT = (
    "A pattern in your past posts, not a tested cause: those posts differed in more than "
    "the time they went out."
)


@dataclass(frozen=True)
class TimedPost:
    """A verified post with its number: the hour it went out in the brand's time zone."""

    hour: int
    value: Decimal
    provisional: bool = False


@dataclass(frozen=True)
class HourRate:
    """One hour of day that posts went out in: how many, and their median rate (unavailable
    with the reason when the hour has too few posts to judge)."""

    hour: int
    posts: int
    rate: MetricValue


@dataclass(frozen=True)
class BestHour:
    channel: str
    # The suggested hour of day (0 to 23, brand time zone), when there is one.
    hour: int | None
    # Why there is no suggestion, when there is none.
    reason: str | None
    # Posts on the channel that have the number, and how many a suggestion needs.
    posts: int
    needed: int
    # Posts that went out in the suggested hour.
    hour_posts: int
    # Median rate of the suggested hour's posts, and of the posts at every other time.
    hour_rate: MetricValue
    other_rate: MetricValue
    window: tuple[date, date]
    # Every hour that posts went out in, earliest first, for a chart of the day.
    hours: tuple[HourRate, ...] = ()


def window(today: date) -> tuple[date, date]:
    return today - timedelta(days=WINDOW_DAYS), today


def _envelope(
    channel: str,
    realm: str,
    span: tuple[date, date],
    *,
    over: str,
    values: Sequence[Decimal],
    reason: str | None,
    provisional: bool,
) -> MetricValue:
    kpi = registry().get(KPI)
    if kpi is None:  # pragma: no cover (the registry ships this KPI)
        raise LookupError(KPI)
    value: str | None = None
    if reason is None and values:
        places = Decimal(1).scaleb(-kpi.decimals)
        value = str(Decimal(median(values)).quantize(places, rounding=ROUND_HALF_EVEN))
    return MetricValue(
        kpi=kpi.key,
        version=kpi.version,
        status="ok" if value is not None else "unavailable",
        value=value,
        unit=kpi.unit,
        classification="calculated" if value is not None else "unavailable",
        reason=None if value is not None else reason or "No posts to take a median of.",
        notes=[CAVEAT] if value is not None else [],
        rows=len(values) if value is not None else 0,
        context={"method": METHOD, "statistic": "median", "channel": channel, "over": over},
        period=span,
        data_realm=realm,
        provisional=provisional and value is not None,
    )


def _too_new(n: int) -> str:
    many = n != 1
    return (
        f"{n} of your posts here {'are' if many else 'is'} too new to count: "
        f"{'they' if many else 'it'} went out less than {MIN_AGE_DAYS} days ago and "
        f"{'their' if many else 'its'} numbers are still arriving."
    )


def best_hour(
    channel: str,
    realm: str,
    posts: Sequence[TimedPost],
    *,
    today: date,
    too_new: int = 0,
) -> BestHour:
    """``best_time@1`` over one channel's posts (deterministic, no model). ``too_new`` is
    how many verified posts were left out for being younger than ``MIN_AGE_DAYS``: the
    reason then says so, instead of reading as if they had no results."""
    span = window(today)
    by_hour: dict[int, list[Decimal]] = {}
    for p in posts:
        by_hour.setdefault(p.hour, []).append(p.value)
    counted = {h: v for h, v in by_hour.items() if len(v) >= MIN_HOUR_POSTS}
    reason: str | None = None
    if len(posts) < MIN_POSTS:
        have = "None" if not posts else f"Only {len(posts)}"
        reason = (
            f"{have} of your posts here from the last {WINDOW_DAYS} days "
            f"{'has' if len(posts) == 1 else 'have'} results yet. A suggestion needs "
            f"{MIN_POSTS}, so the time is your call for now."
        )
        if too_new:
            # The newest posts may well have numbers: say they are too new, not missing.
            reason = (
                f"{_too_new(too_new)} {have} of your older posts here from the last "
                f"{WINDOW_DAYS} days {'has' if len(posts) == 1 else 'have'} results. A "
                f"suggestion needs {MIN_POSTS}, so the time is your call for now."
            )
    elif len(counted) < MIN_HOURS:
        reason = (
            "Your posts here went out at too few different times to compare. Try a few "
            f"other times: a suggestion needs {MIN_HOUR_POSTS} posts at each of "
            f"{MIN_HOURS} hours."
        )
    hours = tuple(
        HourRate(
            h,
            len(values),
            _envelope(
                channel,
                realm,
                span,
                over=f"posts sent {h:02d}:00 to {h:02d}:59",
                values=values,
                reason=None
                if h in counted
                else (
                    f"Only {len(values)} {'post' if len(values) == 1 else 'posts'} went out "
                    f"at this time; an hour is judged from {MIN_HOUR_POSTS}."
                ),
                provisional=any(p.provisional for p in posts if p.hour == h),
            ),
        )
        for h, values in sorted(by_hour.items())
    )
    hour: int | None = None
    if reason is None:
        # Highest median first; then the hour with more posts behind it; then the earlier.
        hour = min(counted, key=lambda h: (-Decimal(median(counted[h])), -len(counted[h]), h))
        rest = [p.value for p in posts if p.hour != hour]
        if Decimal(median(counted[hour])) <= Decimal(median(rest)):
            hour = None
            reason = (
                "No time of day stands out in your results here yet: your posts did about "
                "as well whenever they went out."
            )
    if hour is None:
        none = _envelope(channel, realm, span, over="", values=[], reason=reason, provisional=False)
        return BestHour(channel, None, reason, len(posts), MIN_POSTS, 0, none, none, span, hours)
    at_hour = [p for p in posts if p.hour == hour]
    others = [p for p in posts if p.hour != hour]
    return BestHour(
        channel,
        hour,
        None,
        len(posts),
        MIN_POSTS,
        len(at_hour),
        _envelope(
            channel,
            realm,
            span,
            over=f"posts sent {hour:02d}:00 to {hour:02d}:59",
            values=[p.value for p in at_hour],
            reason=None,
            provisional=any(p.provisional for p in at_hour),
        ),
        _envelope(
            channel,
            realm,
            span,
            over="posts sent at any other time",
            values=[p.value for p in others],
            reason=None,
            provisional=any(p.provisional for p in others),
        ),
        span,
        hours,
    )
