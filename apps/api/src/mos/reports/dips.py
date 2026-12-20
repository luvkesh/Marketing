"""Drops in a brand's key numbers and what to do about them (owner's video note 10), method
``dips@1``.

A *drop* is a key number that moved the wrong way: one of the results overview's numbers
(``reports.overview``) whose change against the period before is worse by at least
``DROP_PERCENT``, or an unusual day (``measurement.anomalies``, still new) that went the
KPI's worse way inside the period. Nothing is stored: every value is read with the same
engine as the Results page, and the change is ``measurement.comparison.change``.

``diagnose`` opens one drop: the number now and before, the same number per channel (worst
first, so the reader sees where it fell), two data checks (fewer days with readings than
before, and sources that are late or never synced: a drop may only be missing data, since
missing is never zero), the unusual days, and suggested fixes.

Fixes come from a fixed playbook (``PLAYBOOK``), chosen in code by the KPI's key and
category and the channel that fell most: never by a model. Each fix names an app page where
a person does the work (a post, an ad change, a page test); nothing here acts on its own,
and every side effect still goes through that page's own flow and the Action Gateway. A fix
is a suggestion of where to start, not a claim of what caused the drop.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.errors import not_found
from mos.measurement import comparison
from mos.measurement import service as measurement
from mos.measurement.freshness import assess
from mos.measurement.models import DataSource, MetricAnomaly, MetricObservation
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.values import MetricValue
from mos.reports import overview as results
from mos.tenancy.models import Brand

METHOD: Final = "dips@1"
# A change at least this many percent the worse way is a drop; at BIG_PERCENT it is a big one.
DROP_PERCENT: Final = Decimal("10")
BIG_PERCENT: Final = Decimal("25")
MAX_CHANNELS: Final = 8
MAX_FIXES: Final = 4
MAX_UNUSUAL: Final = 20
AD_CHANNELS: Final = frozenset({"meta_ads", "google_ads"})

Severity = Literal["big", "drop"]


@dataclass(frozen=True)
class Fix:
    key: str
    title: str
    why: str
    # The brand page where the work is done, relative to /o/{org}/b/{brand}/.
    page: str


PLAYBOOK: Final[dict[str, Fix]] = {
    f.key: f
    for f in (
        Fix(
            "check_data",
            "Check your connected accounts",
            "Some readings are late or missing. Sync or reconnect first: a drop may only be "
            "days the app has not been sent yet.",
            "integrations",
        ),
        Fix(
            "plan_posts",
            "Plan more posts this month",
            "Fewer posts usually means fewer people see you. Plan my month fills the gaps.",
            "calendar/month-plan",
        ),
        Fix(
            "new_post",
            "Make a fresh post",
            "A new post gives people a reason to look again.",
            "studio",
        ),
        Fix(
            "photo_post",
            "Snap a photo, get a post",
            "A real photo of your business is the quickest new post to make.",
            "studio/photo",
        ),
        Fix(
            "best_time",
            "Post at your best times",
            "The calendar suggests the hours your posts did best before.",
            "calendar",
        ),
        Fix(
            "repeat_winner",
            "Repeat what worked",
            "See which posts did better than usual and make one like them again.",
            "analytics/hero-posts",
        ),
        Fix(
            "refresh_ads",
            "Refresh your ads",
            "Ads shown too often to the same people get fewer clicks. New pictures and words help.",
            "ads",
        ),
        Fix(
            "check_budget",
            "Check ad budgets and pacing",
            "A budget that ran out early, or spends too fast, changes what your ads bring.",
            "budgets",
        ),
        Fix(
            "page_test",
            "Test a better landing page",
            "If people arrive but do not act, try a second version of the page.",
            "page-tests",
        ),
        Fix(
            "fix_site",
            "Fix your website",
            "Slow or broken pages lose visitors. See your site's pages and suggestions.",
            "website",
        ),
        Fix(
            "search_queries",
            "See which searches fell",
            "Find the searches you lost clicks on, and the pages behind them.",
            "research/search-queries",
        ),
        Fix(
            "listing",
            "Update your Google listing",
            "Fresh offers, hours and photos help people who search for you nearby.",
            "listing",
        ),
        Fix(
            "email",
            "Send an email to your customers",
            "People who bought before are the easiest to bring back.",
            "email",
        ),
        Fix(
            "whatsapp",
            "Send a WhatsApp broadcast",
            "A short message to people who asked to hear from you.",
            "whatsapp/broadcasts",
        ),
        Fix(
            "leads",
            "Follow up your leads",
            "Leads answered quickly turn into customers more often.",
            "leads",
        ),
        Fix(
            "reviews",
            "Answer your reviews",
            "Replies, to unhappy reviews most of all, show people you listen.",
            "reviews",
        ),
        Fix(
            "inbox",
            "Reply to comments and messages",
            "Unanswered comments and messages cool people off.",
            "inbox",
        ),
    )
}

# By KPI key first, then by category; the first fixes are the likeliest places to start.
BY_KPI: Final[dict[str, tuple[str, ...]]] = {
    "ctr": ("refresh_ads", "repeat_winner", "new_post", "best_time"),
    "cpc": ("refresh_ads", "check_budget", "repeat_winner"),
    "cpm": ("refresh_ads", "check_budget"),
    "conversion_rate": ("page_test", "fix_site", "whatsapp", "email"),
    "qualified_leads": ("leads", "page_test", "whatsapp", "email"),
    "gsc_clicks_non_brand": ("search_queries", "fix_site", "listing"),
    "publishing_success_rate": ("check_data", "new_post"),
}
BY_CATEGORY: Final[dict[str, tuple[str, ...]]] = {
    "reach": ("plan_posts", "new_post", "best_time", "photo_post"),
    "engagement": ("repeat_winner", "new_post", "best_time", "inbox"),
    "traffic": ("plan_posts", "email", "whatsapp", "page_test"),
    "search": ("search_queries", "fix_site", "listing"),
    "leads": ("leads", "page_test", "whatsapp", "email"),
    "revenue": ("email", "whatsapp", "page_test", "check_budget"),
    "efficiency": ("refresh_ads", "check_budget", "page_test"),
    "retention": ("email", "whatsapp", "reviews"),
    "reputation": ("reviews", "inbox", "listing"),
    "site_health": ("fix_site", "page_test"),
    "operations": ("check_data", "new_post"),
}
# When one channel fell most, its own place to act comes first.
BY_CHANNEL: Final[dict[str, tuple[str, ...]]] = {
    "meta_ads": ("refresh_ads", "check_budget"),
    "google_ads": ("refresh_ads", "check_budget"),
    "instagram": ("repeat_winner", "plan_posts"),
    "facebook": ("repeat_winner", "plan_posts"),
    "email": ("email",),
    "whatsapp": ("whatsapp",),
    "organic_search": ("search_queries",),
    "website": ("page_test", "fix_site"),
}


def fixes_for(kpi: KpiDefinition, worst_channel: str | None, data_suspect: bool) -> list[Fix]:
    keys: list[str] = ["check_data"] if data_suspect else []
    keys += BY_CHANNEL.get(worst_channel or "", ())
    keys += BY_KPI.get(kpi.key, BY_CATEGORY.get(kpi.category, ("new_post",)))
    seen: list[str] = []
    for k in keys:
        if k not in seen:
            seen.append(k)
    return [PLAYBOOK[k] for k in seen[:MAX_FIXES]]


def _pct(change: comparison.Change) -> Decimal | None:
    if change.value.status != "ok" or change.value.value is None:
        return None
    return Decimal(change.value.value)


def worse_by(change: comparison.Change) -> Decimal | None:
    """How many percent the number moved the KPI's worse way, or None when it did not."""
    pct = _pct(change)
    if pct is None or change.better is not False:
        return None
    return abs(pct)


def severity(change: comparison.Change) -> Severity | None:
    worse = worse_by(change)
    if worse is None or worse < DROP_PERCENT:
        return None
    return "big" if worse >= BIG_PERCENT else "drop"


def _worse_way(kpi: KpiDefinition, direction: str) -> bool:
    return (direction == "down") == (kpi.direction == "higher_is_better")


@dataclass(frozen=True)
class Drop:
    kpi: KpiDefinition
    severity: Severity
    worse_by: Decimal
    now: MetricValue
    before: MetricValue
    change: comparison.Change
    targeted: bool


@dataclass(frozen=True)
class Unusual:
    anomaly: MetricAnomaly
    kpi: KpiDefinition


@dataclass(frozen=True)
class Drops:
    periods: comparison.Periods
    time_zone: str
    realm: str
    drops: list[Drop]
    unusual: list[Unusual]


async def _unusual(
    session: AsyncSession,
    brand_id: UUID,
    realm: str,
    first: date,
    last: date,
    kpi_key: str | None = None,
    channel: str | None = None,
) -> list[Unusual]:
    """New unusual days inside the period that went their KPI's worse way, newest first."""
    query = select(MetricAnomaly).where(
        MetricAnomaly.brand_id == brand_id,
        MetricAnomaly.data_realm == realm,
        MetricAnomaly.status == "new",
        MetricAnomaly.day >= first,
        MetricAnomaly.day <= last,
    )
    if kpi_key is not None:
        query = query.where(MetricAnomaly.kpi_key == kpi_key)
    if channel is not None:
        query = query.where(MetricAnomaly.channel == channel)
    rows = await session.scalars(
        query.order_by(MetricAnomaly.day.desc(), MetricAnomaly.id.desc()).limit(MAX_UNUSUAL * 3)
    )
    out: list[Unusual] = []
    for row in rows:
        kpi = registry().get(row.kpi_key, row.kpi_version)
        if kpi is not None and _worse_way(kpi, row.direction):
            out.append(Unusual(row, kpi))
    return out[:MAX_UNUSUAL]


async def drops(
    session: AsyncSession,
    brand_id: UUID,
    *,
    days: int,
    now: datetime,
    realm: Literal["live", "demo", "test"] = "live",
    last_day: date | None = None,
) -> Drops:
    """The overview's numbers that dropped, worst first, and the unusual worse days."""
    found = await results.overview(
        session, brand_id, days=days, now=now, realm=realm, last_day=last_day
    )
    out: list[Drop] = []
    for i in found.items:
        sev = severity(i.change)
        worse = worse_by(i.change)
        if sev is None or worse is None:
            continue
        out.append(Drop(i.kpi, sev, worse, i.now, i.before, i.change, i.targeted))
    out.sort(key=lambda d: (not d.targeted, -d.worse_by))
    p = found.periods
    unusual = await _unusual(session, brand_id, realm, p.first, p.last)
    return Drops(p, found.time_zone, realm, out, unusual)


# --- one drop, opened --------------------------------------------------------------------------


@dataclass(frozen=True)
class ChannelMove:
    channel: str
    now: MetricValue
    before: MetricValue
    change: comparison.Change


@dataclass(frozen=True)
class SourceCheck:
    name: str
    channel: str | None
    freshness: str
    last_synced_at: datetime | None


@dataclass(frozen=True)
class Diagnosis:
    kpi: KpiDefinition
    periods: comparison.Periods
    time_zone: str
    realm: str
    channel: str | None
    now: MetricValue
    before: MetricValue
    change: comparison.Change
    severity: Severity | None
    days_with_data: int
    days_with_data_before: int
    channels: list[ChannelMove]
    worst_channel: str | None
    late_sources: list[SourceCheck]
    unusual: list[Unusual]
    fixes: list[Fix]
    notes: list[str]


async def _channels(
    session: AsyncSession, brand_id: UUID, kpi: KpiDefinition, realm: str, first: date, last: date
) -> list[str]:
    rows = await session.scalars(
        select(MetricObservation.channel)
        .where(
            MetricObservation.brand_id == brand_id,
            MetricObservation.data_realm == realm,
            MetricObservation.metric_key.in_(list(kpi.inputs)),
            MetricObservation.channel.is_not(None),
            MetricObservation.period_start >= first,
            MetricObservation.period_end <= last,
        )
        .distinct()
    )
    return sorted(c for c in rows if c is not None)


async def _late_sources(
    session: AsyncSession, brand_id: UUID, realm: str, now: datetime
) -> list[SourceCheck]:
    rows = await session.scalars(
        select(DataSource)
        .where(
            DataSource.brand_id == brand_id,
            DataSource.data_realm == realm,
            DataSource.status == "active",
        )
        .order_by(DataSource.name, DataSource.id)
    )
    out: list[SourceCheck] = []
    for s in rows:
        state = assess(s.last_synced_at, s.freshness_sla_hours, now)
        if state.status in ("stale", "never_synced"):
            out.append(SourceCheck(s.name, s.channel, state.status, s.last_synced_at))
    return out


def _channel_order(move: ChannelMove) -> tuple[int, Decimal]:
    """Worst first: moves the worse way by size, then the rest, then those with no change."""
    pct = _pct(move.change)
    if pct is None:
        return (2, Decimal(0))
    worse = worse_by(move.change)
    if worse is not None:
        return (0, -worse)
    return (1, -abs(pct))


async def diagnose(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kpi_key: str,
    days: int,
    now: datetime,
    realm: Literal["live", "demo", "test"] = "live",
    channel: str | None = None,
    last_day: date | None = None,
) -> Diagnosis:
    kpi = registry().get(kpi_key)
    if kpi is None or kpi.requires_context:
        raise not_found("kpi")
    zone = await session.scalar(select(Brand.timezone).where(Brand.id == brand_id)) or "UTC"
    span = comparison.periods(days, last_day or results.yesterday(zone, now))

    async def total(first: date, last: date, on: str | None) -> measurement.Total:
        return await measurement.kpi_total(
            session,
            brand_id,
            kpi_key=kpi.key,
            period_start=first,
            period_end=last,
            channel=on,
            realm=realm,
        )

    current = await total(span.first, span.last, channel)
    earlier = await total(span.before_first, span.before_last, channel)
    moved = comparison.change(current.value, earlier.value, kpi.direction)

    moves: list[ChannelMove] = []
    if channel is None:
        for c in (await _channels(session, brand_id, kpi, realm, span.before_first, span.last))[
            :MAX_CHANNELS
        ]:
            a = await total(span.first, span.last, c)
            b = await total(span.before_first, span.before_last, c)
            moves.append(
                ChannelMove(c, a.value, b.value, comparison.change(a.value, b.value, kpi.direction))
            )
        moves.sort(key=_channel_order)
    worst = channel or next((m.channel for m in moves if worse_by(m.change) is not None), None)

    late = await _late_sources(session, brand_id, realm, now)
    if channel is not None:
        late = [s for s in late if s.channel in (channel, None)]
    thinner = current.days_with_data < earlier.days_with_data
    notes = [
        f"The last {days} full days in the brand's time zone ({zone}), against the {days} "
        "days before.",
        "Suggested fixes are places to start, chosen by the kind of number and where it fell; "
        "they are not a finding of what caused the drop.",
    ]
    if thinner:
        notes.append(
            f"Readings cover {current.days_with_data} of {days} days now against "
            f"{earlier.days_with_data} before: part of the drop may be days with no readings."
        )
    unusual = await _unusual(
        session, brand_id, realm, span.first, span.last, kpi_key=kpi.key, channel=channel
    )
    return Diagnosis(
        kpi=kpi,
        periods=span,
        time_zone=zone,
        realm=realm,
        channel=channel,
        now=current.value,
        before=earlier.value,
        change=moved,
        severity=severity(moved),
        days_with_data=current.days_with_data,
        days_with_data_before=earlier.days_with_data,
        channels=moves,
        worst_channel=worst,
        late_sources=late,
        unusual=unusual,
        fixes=fixes_for(kpi, worst, data_suspect=thinner or bool(late)),
        notes=notes,
    )
