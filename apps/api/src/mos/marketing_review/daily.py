"""The morning page in code, method ``daily@1``: yesterday's numbers for "The Daily Grow".

Yesterday is the brand's own calendar day before today, in its time zone; each number is
set against the day before it, the same way the weekly review (``review@1``) sets last week
against the week before, and with its rules: every number is a ``MetricValue``, a day with
no row is unavailable with the reason (missing is not zero), and a change is only given
when both days have a value and the day before is not zero.

- the KPIs the brand's goals target (else the review's defaults), read-only
  (``measurement.kpi_total``: nothing is stored or audited, the page is read every morning),
  and Lead Hunter's leads found, calls booked, leads won and ready to buy once the brand has
  leads;
- ad spend, and orders and their value after refunds, per currency;
- the posts that went out yesterday, each with its impressions when the platform has sent
  them (most seen first);
- yesterday's sales by where the customer came from (last visit before the order,
  ``attribution@1``), or why that cannot be said;
- what each post brought in yesterday: the orders whose last visit came through a tracked
  link made for that planned post (``tracked_link.calendar_entry_id``), by the same shares,
  whenever the post went out; posts without such a link cannot be credited and are not
  guessed at;
- the approvals waiting, open booking checkouts and new ideas, counted now;
- at most three things to do today, from the weekly review's rules without its "look into a
  KPI that fell" (a single day swings too much to call a fall).

Nothing is stored: the page is worked out when it is read, so it always shows what is known
now, including numbers a platform sent late.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import attribution
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.core.money import exponent
from mos.customers.groups import brand_zone
from mos.governance import approvals
from mos.integrations.models import IntegrationAccount
from mos.marketing_review.service import (
    Week,
    _best_idea,
    _bounds,
    _kpis,
    _money_facts,
    _mv,
    _now_facts,
    candidates,
    change_pct,
    top_three,
)
from mos.measurement import lead_readings
from mos.measurement import posts as post_numbers
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from mos.measurement.registry import registry
from mos.paylinks.models import TrackedLink
from mos.planning.models import CalendarEntry
from mos.publishing.models import Publication
from mos.tenancy.models import Brand, Organization

METHOD: Final = "daily@1"
LABELS: Final = ("yesterday", "day_before")
MAX_POSTS: Final = 20
# Sales by where they came from: the last visit before each order.
MODEL: Final = "last_touch"


def yesterday(today: date) -> Week:
    """The one whole day before ``today``."""
    day = today - timedelta(days=1)
    return Week(day, day)


async def _lead_kpis(
    session: AsyncSession, brand_id: UUID, realm: str, shown: list[str]
) -> list[str]:
    """Lead Hunter's funnel (found, calls booked, won, ready to buy), for a brand that has
    it: its source is made by the first round that finds a lead, so a brand without Lead
    Hunter's leads gets no rows of unavailable numbers. Numbers its goals already show are
    not shown twice."""
    has = await session.scalar(
        select(DataSource.id).where(
            DataSource.brand_id == brand_id,
            DataSource.kind == lead_readings.KIND,
            DataSource.data_realm == realm,
        )
    )
    return [] if has is None else [k for k in lead_readings.ALL_KEYS if k not in shown]


async def _kpi_facts(
    session: AsyncSession,
    brand_id: UUID,
    day: Week,
    realm: str,
    today: date,
    keys: list[str] | None = None,
) -> list[dict[str, Any]]:
    out = []
    for key in await _kpis(session, brand_id) if keys is None else keys:
        values = []
        for d in (day, day.before):
            total = await measurement.kpi_total(
                session,
                brand_id,
                kpi_key=key,
                period_start=d.start,
                period_end=d.end,
                realm=realm,
                today=today,
            )
            values.append(total.value.model_dump(mode="json"))
        pct, why = change_pct(values[0], values[1], "day")
        kpi = registry().get(key)
        assert kpi is not None  # noqa: S101 (filtered to registry keys)
        out.append(
            {
                "key": f"kpi:{key}",
                "kind": "kpi",
                "label": kpi.name,
                "higher_is_better": kpi.direction == "higher_is_better",
                LABELS[0]: values[0],
                LABELS[1]: values[1],
                "change": _mv(
                    f"{key}_change",
                    pct,
                    "percent",
                    day,
                    realm,
                    classification="calculated",
                    reason=why,
                ),
            }
        )
    return out


def _picture(content: dict[str, Any] | None) -> str | None:
    found = approvals.picture_of(content or {})
    return None if found is None else str(found)


async def _posts(
    session: AsyncSession, brand_id: UUID, day: Week, zone: ZoneInfo, realm: str, today: date
) -> list[dict[str, Any]]:
    """Yesterday's published posts, most seen first; a post the platform has sent no numbers
    for yet keeps its place after them with its impressions unavailable."""
    start, end = _bounds(day, zone)
    posts = (
        await session.scalars(
            select(Publication)
            .where(
                Publication.brand_id == brand_id,
                Publication.data_realm == realm,
                Publication.status == "published",
                Publication.published_at >= start,
                Publication.published_at < end,
            )
            .order_by(Publication.published_at.desc(), Publication.id)
            .limit(MAX_POSTS)
        )
    ).all()
    out: list[tuple[int, dict[str, Any]]] = []
    for post in posts:
        impressions: dict[str, Any] | None = None
        account = (
            None
            if post.integration_account_id is None
            else await session.get(IntegrationAccount, post.integration_account_id)
        )
        if account is not None and account.data_source_id is not None and post.external_id:
            found = await post_numbers.post_metrics(
                session,
                brand_id,
                data_source_id=account.data_source_id,
                post_ref=post.external_id,
                today=today,
            )
            value = next((v for v in found.values if v.kpi == "impressions"), None)
            if value is not None:
                impressions = value.model_dump(mode="json")
        if impressions is None:
            impressions = _mv(
                "impressions",
                None,
                "count",
                day,
                realm,
                reason="The platform has not sent this post's numbers yet.",
            )
        seen = int(impressions["value"]) if impressions["status"] == "ok" else -1
        out.append(
            (
                seen,
                {
                    "publication_id": str(post.id),
                    "channel": post.channel,
                    "url": post.url,
                    "published_at": post.published_at.isoformat() if post.published_at else None,
                    "impressions": impressions,
                    # Its first picture, for a thumbnail (None: a video or text post).
                    "picture_version_id": _picture(post.content),
                },
            )
        )
    out.sort(key=lambda p: -p[0])
    return [p for _, p in out]


async def _sales_by_channel(
    session: AsyncSession, brand_id: UUID, day: Week, zone: ZoneInfo, realm: str
) -> dict[str, Any]:
    start, end = _bounds(day, zone)
    found = await attribution.report(session, brand_id, start, end, MODEL, realm=realm)

    def money(minor: int, currency: str) -> dict[str, Any]:
        return _mv(
            "attributed_sales",
            Decimal(minor).scaleb(-exponent(currency)),
            "currency",
            day,
            realm,
            classification="calculated",
            currency=currency,
        )

    return {
        "status": found.status,
        "reason": found.reason,
        "model": found.model,
        "method": found.method,
        "orders": found.orders,
        "orders_with_touchpoints": found.orders_with_touchpoints,
        "by_channel": [
            {"channel": c.key, "orders": c.orders, "sales": money(c.credited_minor, c.currency)}
            for c in found.by_channel
        ],
        "unattributed": [
            {"orders": c.orders, "sales": money(c.credited_minor, c.currency)}
            for c in found.unattributed
        ],
        "limitations": list(found.limitations),
    }


async def _post_sales(
    session: AsyncSession, brand_id: UUID, day: Week, zone: ZoneInfo, realm: str
) -> dict[str, Any]:
    links = (
        await session.execute(
            select(TrackedLink.code, TrackedLink.calendar_entry_id).where(
                TrackedLink.brand_id == brand_id, TrackedLink.calendar_entry_id.is_not(None)
            )
        )
    ).all()
    entry_of = {code: entry for code, entry in links}
    start, end = _bounds(day, zone)
    credits = await attribution.by_content(
        session, brand_id, start, end, MODEL, list(entry_of), realm=realm
    )
    by_entry: dict[UUID, dict[str, list[int]]] = {}
    for c in credits:
        entry = entry_of[c.content]
        assert entry is not None  # noqa: S101 (only links made for a post)
        sums = by_entry.setdefault(entry, {}).setdefault(c.currency, [0, 0])
        sums[0] += c.credited_minor
        sums[1] += c.orders
    entries = {
        e.id: e
        for e in (
            await session.scalars(
                select(CalendarEntry).where(
                    CalendarEntry.brand_id == brand_id, CalendarEntry.id.in_(list(by_entry))
                )
            )
        ).all()
    }
    published = {
        p.calendar_entry_id: p
        for p in (
            await session.scalars(
                select(Publication)
                .where(
                    Publication.brand_id == brand_id,
                    Publication.calendar_entry_id.in_(list(by_entry)),
                    Publication.status == "published",
                )
                .order_by(Publication.published_at)
            )
        ).all()
    }
    posts: list[dict[str, Any]] = []
    for entry_id, per_currency in by_entry.items():
        planned = entries.get(entry_id)
        post = published.get(entry_id)
        for currency, (minor, orders) in sorted(per_currency.items()):
            posts.append(
                {
                    "calendar_entry_id": str(entry_id),
                    "topic": None if planned is None else planned.topic,
                    "channel": None if planned is None else planned.channel,
                    "publication_id": None if post is None else str(post.id),
                    "url": None if post is None else post.url,
                    "orders": orders,
                    "sales": _mv(
                        "attributed_sales",
                        Decimal(minor).scaleb(-exponent(currency)),
                        "currency",
                        day,
                        realm,
                        classification="calculated",
                        currency=currency,
                    ),
                }
            )
    posts.sort(key=lambda p: (-Decimal(p["sales"]["value"]), p["calendar_entry_id"]))
    return {
        "model": MODEL,
        "posts_with_links": len({e for e in entry_of.values()}),
        "posts": posts,
    }


async def edition(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    realm: str = "live",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Today's page: ``today`` is today in the brand's time zone, the numbers are yesterday's
    against the day before."""
    moment = now or datetime.now(UTC)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    today = moment.astimezone(zone).date()
    day = yesterday(today)
    org = await session.get(Organization, ctx.org_id)
    currency = org.default_currency if org is not None else "INR"
    goals = await _kpis(session, brand_id)
    leads = await _lead_kpis(session, brand_id, realm, goals)
    numbers = [
        *await _kpi_facts(session, brand_id, day, realm, today, [*goals, *leads]),
        *await _money_facts(
            session, brand_id, day, zone, realm, currency, labels=LABELS, span="day"
        ),
    ]
    for fact in numbers:
        if fact["kind"] == "orders":
            # The money's change is "change"; the number of orders moves on its own (fewer,
            # larger orders can raise the value).
            pct, why = change_pct(fact[LABELS[0]], fact[LABELS[1]], "day")
            fact["count_change"] = _mv(
                "orders_change", pct, "percent", day, realm, classification="calculated", reason=why
            )
    counts = await _now_facts(session, brand_id, day, realm, moment)
    found = candidates(counts, await _best_idea(session, brand_id, realm))
    actions = top_three([a for a in found if not a.key.startswith("look_into:")])
    return {
        "today": today,
        "day": day.start,
        "day_before": day.before.start,
        "timezone": brand.timezone,
        "method": METHOD,
        "data_realm": realm,
        "numbers": numbers,
        "posts": await _posts(session, brand_id, day, zone, realm, today),
        "sales_by_channel": await _sales_by_channel(session, brand_id, day, zone, realm),
        "post_sales": await _post_sales(session, brand_id, day, zone, realm),
        "waiting": counts,
        "actions": [a.as_json() for a in actions],
        "made_at": moment,
    }
