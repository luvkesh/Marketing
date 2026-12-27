"""What other modules read about a brand's first-party orders and conversions.

Every read is for one brand, one realm and one window ``[start, end)`` of the order's (or
conversion's) own time; the session is a tenant session, so row-level security scopes it to
the organization. Demo and live never mix: the realm is always named.

Money stays integer minor units per currency: totals in different currencies are separate
rows, never added (OD-18). Refunds count against the order they refund, in the order's
window, whenever they were made up to the last full day (a full-days total does not move
with today's refunds: callers pass ``refunds_before``, the start of today). A margin total
is given only when every order in it has a margin; otherwise it is None with how many had
one (missing is never zero).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import attribution, commercial
from mos.commerce.models import Conversion, CustomerOrder, counted, kept_margin, refunded_by
from mos.core.timezones import known_zone
from mos.measurement import orders as order_readings
from mos.measurement import platform_reported

Realm = Literal["live", "demo", "test"]
AttributionReport = attribution.Report
PlatformFigures = platform_reported.PlatformFigures
MAX_ROWS = 5_000


@dataclass(frozen=True)
class OrderView:
    id: UUID
    brand_id: UUID
    source: str
    external_id: str
    ordered_at: datetime
    currency: str
    value_minor: int
    refunded_minor: int
    margin_minor: int | None
    customer_ref: str | None
    data_realm: str

    @property
    def net_minor(self) -> int:
        return self.value_minor - self.refunded_minor


@dataclass(frozen=True)
class Revenue:
    """One currency's orders in a window."""

    currency: str
    orders: int
    gross_minor: int
    refunded_minor: int
    net_minor: int
    # Every order's margin added up, or None when some order has none.
    margin_minor: int | None
    orders_with_margin: int
    customers: int
    # Of the orders without a margin, payment-link payments (they never carry one).
    paylinks_without_margin: int = 0


@dataclass(frozen=True)
class ConversionView:
    id: UUID
    brand_id: UUID
    source: str
    external_id: str
    name: str
    occurred_at: datetime
    value_minor: int | None
    currency: str | None
    customer_ref: str | None
    data_realm: str


@dataclass(frozen=True)
class ConversionCount:
    name: str
    conversions: int


def _order(row: CustomerOrder) -> OrderView:
    return OrderView(
        row.id,
        row.brand_id,
        row.source,
        row.external_id,
        row.ordered_at,
        row.currency,
        row.value_minor,
        row.refunded_minor,
        row.margin_minor,
        row.customer_ref,
        row.data_realm,
    )


def _conversion(row: Conversion) -> ConversionView:
    return ConversionView(
        row.id,
        row.brand_id,
        row.source,
        row.external_id,
        row.name,
        row.occurred_at,
        row.value_minor,
        row.currency,
        row.customer_ref,
        row.data_realm,
    )


async def orders(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    *,
    realm: Realm = "live",
    limit: int = MAX_ROWS,
    offset: int = 0,
) -> list[OrderView]:
    """Orders in the window, newest first (at most ``limit``, after skipping ``offset``)."""
    rows = await session.scalars(
        select(CustomerOrder)
        .where(*_listed(brand_id, start, end, realm))
        .order_by(CustomerOrder.ordered_at.desc(), CustomerOrder.id.desc())
        .offset(offset)
        .limit(min(limit, MAX_ROWS))
    )
    return [_order(r) for r in rows]


def _listed(brand_id: UUID, start: datetime, end: datetime, realm: str) -> list[Any]:
    return [
        CustomerOrder.brand_id == brand_id,
        CustomerOrder.data_realm == realm,
        CustomerOrder.ordered_at >= start,
        CustomerOrder.ordered_at < end,
        counted(),
    ]


async def order_count(
    session: AsyncSession, brand_id: UUID, start: datetime, end: datetime, *, realm: Realm = "live"
) -> int:
    """How many orders ``orders`` lists for the window, for paging through them all."""
    found = await session.scalar(
        select(func.count()).select_from(CustomerOrder).where(*_listed(brand_id, start, end, realm))
    )
    return int(found or 0)


async def orders_by_id(session: AsyncSession, ids: Sequence[UUID]) -> list[OrderView]:
    if not ids:
        return []
    rows = await session.scalars(select(CustomerOrder).where(CustomerOrder.id.in_(list(ids))))
    return [_order(r) for r in rows]


async def revenue(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    *,
    realm: Realm = "live",
    refunds_before: datetime | None = None,
) -> list[Revenue]:
    """First-party revenue per currency (none when the window has no orders: the caller
    says unavailable, never zero)."""
    o = CustomerOrder
    # Refunds made before ``refunds_before`` (every refund when None).
    refunded = refunded_by(refunds_before)
    rows = await session.execute(
        select(
            o.currency,
            func.count(),
            func.sum(o.value_minor),
            func.sum(refunded),
            # After refunds, as sales are (a refunded order keeps none of its margin).
            func.sum(kept_margin(refunded)),
            func.count(o.margin_minor),
            func.count(func.distinct(o.customer_ref)),
            # Payment-link payments never carry a margin: said when a margin is missing.
            func.count().filter(o.source == "paylink", o.margin_minor.is_(None)),
        )
        .where(
            o.brand_id == brand_id,
            o.data_realm == realm,
            o.ordered_at >= start,
            o.ordered_at < end,
            counted(),
        )
        .group_by(o.currency)
        .order_by(o.currency)
    )
    out = []
    for currency, count, gross, back, margin, with_margin, people, links in rows:
        out.append(
            Revenue(
                currency,
                int(count),
                int(gross),
                int(back),
                int(gross) - int(back),
                int(margin) if with_margin == count and margin is not None else None,
                int(with_margin),
                int(people),
                int(links),
            )
        )
    return out


async def conversions(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    *,
    realm: Realm = "live",
    name: str | None = None,
    limit: int = MAX_ROWS,
) -> list[ConversionView]:
    stmt = select(Conversion).where(
        Conversion.brand_id == brand_id,
        Conversion.data_realm == realm,
        Conversion.occurred_at >= start,
        Conversion.occurred_at < end,
    )
    if name is not None:
        stmt = stmt.where(Conversion.name == name)
    rows = await session.scalars(
        stmt.order_by(Conversion.occurred_at.desc(), Conversion.id.desc()).limit(
            min(limit, MAX_ROWS)
        )
    )
    return [_conversion(r) for r in rows]


async def conversion_counts(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    *,
    realm: Realm = "live",
) -> list[ConversionCount]:
    """First-party conversions per name, each counted once (their dedup key)."""
    rows = await session.execute(
        select(Conversion.name, func.count())
        .where(
            Conversion.brand_id == brand_id,
            Conversion.data_realm == realm,
            Conversion.occurred_at >= start,
            Conversion.occurred_at < end,
        )
        .group_by(Conversion.name)
        .order_by(Conversion.name)
    )
    return [ConversionCount(n, int(c)) for n, c in rows]


async def attribution_report(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: attribution.Model,
    *,
    realm: Realm = "live",
    refunds_before: datetime | None = None,
) -> attribution.Report:
    """First-party revenue per channel and per our campaign under one attribution model
    (first_touch, last_touch, linear), with its method, window, coverage and limitations;
    ``unavailable`` with the reason when it cannot be said."""
    return await attribution.report(
        session, brand_id, start, end, model, realm=realm, refunds_before=refunds_before
    )


async def attribution_reports(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    models: Sequence[attribution.Model] = attribution.MODELS,
    *,
    realm: Realm = "live",
    refunds_before: datetime | None = None,
) -> dict[attribution.Model, attribution.Report]:
    """``attribution_report`` for several models over one window, reading the orders once."""
    return await attribution.reports(
        session, brand_id, start, end, models, realm=realm, refunds_before=refunds_before
    )


async def platform_reported_figures(
    session: AsyncSession,
    brand_id: UUID,
    start: date,
    end: date,
    *,
    realm: Realm = "live",
) -> list[platform_reported.PlatformFigures]:
    """What each platform says it converted, per platform, labelled ``platform_reported``.
    Never add these up across platforms or to first-party numbers (P7 exit 4)."""
    return await platform_reported.by_platform(session, brand_id, start, end, realm=realm)


CommercialSummary = commercial.Summary
CommercialWindow = commercial.Window


async def commercial_summary(
    session: AsyncSession,
    brand_id: UUID,
    window: commercial.Window,
    *,
    realm: Realm = "live",
) -> commercial.Summary:
    """Ad spend, first-party sales, MER, ROAS per attribution model, CAC and what is left
    after ad spend, for one brand, realm and window (backlog 7.7.1). Every number is a
    ``MetricValue`` naming its model and window."""
    return await commercial.summary(session, brand_id, window, realm=realm)


CampaignCredit = attribution.CampaignCredit


async def campaign_credit(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: attribution.Model,
    *,
    realm: Realm = "live",
    refunds_before: datetime | None = None,
) -> list[attribution.CampaignCredit]:
    """Sales and margin credited to each of our campaigns under one attribution model, for
    orders placed in ``[start, end)``, per currency."""
    return await attribution.by_campaign(
        session, brand_id, start, end, model, realm=realm, refunds_before=refunds_before
    )


async def attribution_report_and_campaign_credit(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: attribution.Model,
    *,
    realm: Realm = "live",
    refunds_before: datetime | None = None,
) -> tuple[attribution.Report, list[attribution.CampaignCredit]]:
    """``attribution_report`` and, when it is ``ok``, ``campaign_credit`` (else none), for
    one model and window, reading the orders once."""
    return await attribution.report_and_campaigns(
        session, brand_id, start, end, model, realm=realm, refunds_before=refunds_before
    )


async def order_days(
    session: AsyncSession,
    brand_id: UUID,
    first: date,
    last: date,
    time_zone: str,
    *,
    realm: Literal["live", "demo"] = "live",
    refunds_before: datetime | None = None,
) -> dict[date, order_readings.Day]:
    """Each of the brand's days from ``first`` to ``last`` (its own time zone) that had orders:
    the net sales per currency, as Sales counts them (``revenue``), and what first touch and
    last touch credit each channel with (``attribution.report`` over that day). For the
    daily readings Results reads (``mos.measurement.orders``). Refunds made before
    ``refunds_before`` count, as on Money (the start of today: today's are not in yet)."""
    zone = known_zone(time_zone)
    start = datetime.combine(first, time(), zone)
    end = datetime.combine(last + timedelta(days=1), time(), zone)
    o = CustomerOrder
    local_day = func.date(func.timezone(zone.key, o.ordered_at))
    rows = await session.execute(
        select(
            local_day,
            o.currency,
            func.sum(o.value_minor - refunded_by(refunds_before)),
            func.count(),
        )
        .where(
            o.brand_id == brand_id,
            o.data_realm == realm,
            o.ordered_at >= start,
            o.ordered_at < end,
            counted(),
        )
        .group_by(local_day, o.currency)
        .order_by(local_day, o.currency)
    )
    sales: dict[date, list[order_readings.Sale]] = {}
    for day, currency, net, count in rows:
        sales.setdefault(day, []).append(order_readings.Sale(currency, int(net), int(count)))
    out: dict[date, order_readings.Day] = {}
    for day, day_sales in sales.items():
        day_start = datetime.combine(day, time(), zone)
        day_end = datetime.combine(day + timedelta(days=1), time(), zone)
        credits: list[order_readings.Credit] = []
        for model in order_readings.STORED_MODELS:
            found = await attribution.report(
                session,
                brand_id,
                day_start,
                day_end,
                model,
                realm=realm,
                refunds_before=refunds_before,
            )
            credits += [
                order_readings.Credit(model, c.key, c.currency, c.credited_minor, c.orders)
                for c in found.by_channel
                if c.key is not None
            ]
        out[day] = order_readings.Day(day_sales, credits)
    return out
