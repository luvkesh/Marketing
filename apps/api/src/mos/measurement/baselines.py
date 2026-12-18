"""How a post did against the brand's usual posts (backlog 7.3.1).

A baseline is the brand's verified posts on one channel, in one format (and for one
audience where the platform reports it) and in one data realm, published in the trailing
90 days. For each post KPI (``POST_KPIS``, from the versioned registry, computed in code
by ``mos.measurement.posts``) it holds the posts that have the number, their median and
their median absolute deviation (MAD). Each post then gets, per KPI:

- its percentile: the share of the baseline's posts below it, with ties counted half
  (mid-rank), so the middle post is at 50;
- its robust z-score: (value - median) / (1.4826 x MAD), the number of usual spreads it
  sits above or below the middle; 1.4826 makes the MAD match a standard deviation for
  normally spread numbers.

Missing is never zero: a post whose number is unavailable is left out of the baseline
and its standing is unavailable with the same reason. A baseline with fewer than 20 posts
gives every standing ``unavailable`` with the reason, and a MAD of zero (most posts have
the same number) makes the z-score unavailable. Demo and live posts are never in one
baseline. The caller (publishing) says which posts are verified; measurement only reads
their numbers, so nothing here is stored and every value can be computed again from the
stored observations.

Numbers are compared at each post's newest snapshot. A post younger than the platform's
settlement window is provisional, and so is its standing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from statistics import median
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.measurement.posts import POST_KPIS, PostNumbers, latest_numbers
from mos.measurement.registry import registry
from mos.measurement.values import MetricValue

METHOD = "post_baseline@1"
WINDOW_DAYS = 90
MIN_POSTS = 20
# Scales the MAD to a standard deviation for normally spread numbers.
MAD_SCALE = Decimal("1.4826")
PERCENTILE = "post_percentile"
ROBUST_Z = "post_robust_z"


@dataclass(frozen=True)
class BaselinePost:
    """A verified post as the caller knows it: its own id (``key``), where its numbers
    are read (data source and the platform's post id), and how it was published."""

    key: str
    data_source_id: UUID
    post_ref: str
    channel: str
    format: str
    published_on: date


@dataclass(frozen=True)
class GroupKey:
    channel: str
    format: str
    audience: str | None
    data_realm: str


@dataclass(frozen=True)
class Baseline:
    group: GroupKey
    kpi: str
    window: tuple[date, date]
    posts: int
    median: Decimal | None
    mad: Decimal | None
    # Why the baseline cannot rank posts, when it cannot.
    reason: str | None


@dataclass(frozen=True)
class Standing:
    """One post's KPI against its baseline."""

    key: str
    kpi: str
    value: MetricValue
    percentile: MetricValue
    robust_z: MetricValue
    baseline: Baseline


@dataclass(frozen=True)
class PostStandings:
    key: str
    group: GroupKey | None
    as_of: date | None
    standings: dict[str, Standing]
    # Why the post has no standings at all (no numbers read yet), when it has none.
    reason: str | None


def _q(value: Decimal, places: int) -> str:
    return str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN))


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _envelope(
    kind: str,
    unit: str,
    *,
    kpi: str,
    baseline: Baseline,
    value: str | None,
    reason: str | None,
    inputs: dict[str, str | None],
    provisional: bool,
) -> MetricValue:
    g = baseline.group
    return MetricValue(
        kpi=kind,
        version=1,
        status="ok" if value is not None else "unavailable",
        value=value,
        unit=unit,
        classification="calculated" if value is not None else "unavailable",
        reason=reason,
        inputs=inputs,
        rows=baseline.posts,
        context={
            "kpi": kpi,
            "method": METHOD,
            "channel": g.channel,
            "format": g.format,
            **({"audience": g.audience} if g.audience else {}),
        },
        period=baseline.window,
        data_realm=g.data_realm,
        provisional=provisional,
    )


def _label(group: GroupKey) -> str:
    who = f" for {group.audience}" if group.audience else ""
    return f"{group.channel} {group.format} posts{who}"


def baseline_of(
    group: GroupKey, kpi: str, window: tuple[date, date], values: list[Decimal]
) -> Baseline:
    """The baseline of one group and KPI over the values its posts have."""
    name = registry().get(kpi)
    title = name.name.lower() if name else kpi
    if len(values) < MIN_POSTS:
        reason = (
            f"Only {len(values)} {_label(group)} in the last {WINDOW_DAYS} days have a "
            f"{title}; a baseline needs at least {MIN_POSTS}."
        )
        return Baseline(group, kpi, window, len(values), None, None, reason)
    mid = Decimal(median(values))
    mad = Decimal(median([abs(v - mid) for v in values]))
    return Baseline(group, kpi, window, len(values), mid, mad, None)


def standing(key: str, value: MetricValue, baseline: Baseline, values: list[Decimal]) -> Standing:
    """A post's percentile and robust z-score against its baseline, or each unavailable
    with the reason. ``values`` are the baseline's numbers (the post's own among them)."""
    kpi = f"{value.kpi}@{value.version}"
    inputs: dict[str, str | None] = {
        "value": value.value,
        "median": None if baseline.median is None else _plain(baseline.median),
        "mad": None if baseline.mad is None else _plain(baseline.mad),
        "posts": str(baseline.posts),
    }
    pct: str | None = None
    z: str | None = None
    pct_reason: str | None
    z_reason: str | None
    if value.status != "ok" or value.value is None:
        pct_reason = z_reason = value.reason or "This post's number is unavailable."
    elif baseline.reason is not None:
        pct_reason = z_reason = baseline.reason
    else:
        x = Decimal(value.value)
        below = sum(1 for v in values if v < x)
        equal = sum(1 for v in values if v == x)
        inputs |= {"below": str(below), "equal": str(equal)}
        pct = _q((Decimal(below) + Decimal(equal) / 2) / len(values) * 100, 1)
        pct_reason = None
        assert baseline.median is not None  # noqa: S101 (set when there is no reason)
        assert baseline.mad is not None  # noqa: S101
        if baseline.mad == 0:
            z_reason = (
                "Most of these posts have the same number, so a usual spread cannot be "
                "measured (the median absolute deviation is zero)."
            )
        else:
            z = _q((x - baseline.median) / (MAD_SCALE * baseline.mad), 2)
            z_reason = None

    def envelope(kind: str, unit: str, out: str | None, reason: str | None) -> MetricValue:
        return _envelope(
            kind,
            unit,
            kpi=kpi,
            baseline=baseline,
            value=out,
            reason=reason,
            inputs=inputs,
            provisional=value.provisional,
        )

    return Standing(
        key,
        value.kpi,
        value,
        envelope(PERCENTILE, "percent", pct, pct_reason),
        envelope(ROBUST_Z, "score", z, z_reason),
        baseline,
    )


async def standings(
    session: AsyncSession,
    brand_id: UUID,
    posts: Sequence[BaselinePost],
    *,
    today: date,
    kpis: Sequence[str] = POST_KPIS,
) -> list[PostStandings]:
    """Every given post's standing per KPI against the baseline of its group, as of
    ``today`` (the trailing 90 days ending today). Posts published before the window are
    not ranked; the caller passes only verified posts."""
    window = (today - timedelta(days=WINDOW_DAYS - 1), today)
    inside = [p for p in posts if window[0] <= p.published_on <= window[1]]
    numbers = await latest_numbers(
        session, brand_id, [(p.data_source_id, p.post_ref) for p in inside], today=today
    )
    groups: dict[GroupKey, list[tuple[BaselinePost, PostNumbers]]] = {}
    out: list[PostStandings] = []
    for p in inside:
        n = numbers.get((p.data_source_id, p.post_ref))
        if n is None:
            out.append(
                PostStandings(p.key, None, None, {}, "No numbers have been read for this post yet.")
            )
            continue
        group = GroupKey(p.channel, p.format, n.audience, n.data_realm)
        groups.setdefault(group, []).append((p, n))
    for group, members in groups.items():
        per_kpi: dict[str, tuple[Baseline, list[Decimal]]] = {}
        for kpi in kpis:
            values = [
                Decimal(v.value)
                for _, n in members
                if (v := n.values.get(kpi)) is not None and v.status == "ok" and v.value is not None
            ]
            per_kpi[kpi] = (baseline_of(group, kpi, window, values), values)
        for p, n in members:
            found = {
                kpi: standing(p.key, n.values[kpi], b, values)
                for kpi, (b, values) in per_kpi.items()
                if kpi in n.values
            }
            out.append(PostStandings(p.key, group, n.as_of, found, None))
    order = {p.key: i for i, p in enumerate(inside)}
    return sorted(out, key=lambda s: order[s.key])
