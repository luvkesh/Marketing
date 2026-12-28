"""Attribution of first-party orders to the touchpoints that led to them (backlog 7.6.2).

Method ``attribution@1``: the touchpoints an order came with that fall in the 30 days up to
it (``LOOKBACK``) are eligible.

- ``first_touch``: the oldest eligible touchpoint gets the whole order;
- ``last_touch``: the newest gets it;
- ``linear``: each eligible touchpoint gets an even share. Only shown when at least the
  brand's configured share of orders in the window have a touchpoint (60% unless set):
  below that, an even split over the few tagged orders would say more than we know, so the
  report is ``unavailable`` with the reason.

Shares are stored, not money (``attribution_record``). A report splits each order's net
value (after refunds) by them in whole minor units, the remainder going to the largest
fractions first, so the credited amounts of an order always add up to it exactly. Totals
are per currency and never added across currencies. Orders without an eligible touchpoint
are reported as unattributed, never spread over the others.

Platform-reported conversions are another thing entirely: each ad platform's own count,
by its own attribution rules, of what its ads led to. They are shown per platform, labelled
``platform_reported``, and never added up across platforms or to first-party numbers
(P7 exit 4; ``mos.measurement.platform_reported``).

Every report names its model, method, window and limitations. Attributed revenue is not
incremental revenue: that needs an experiment (P8).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final, Literal, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import utm
from mos.commerce.models import (
    AttributionRecord,
    AttributionSetting,
    CustomerOrder,
    OrderTouchpoint,
    counted,
    kept_margin,
    refunded_by,
)
from mos.core.db import OrgContext
from mos.core.ids import uuid7

Model = Literal["first_touch", "last_touch", "linear"]
MODELS: Final[tuple[Model, ...]] = ("first_touch", "last_touch", "linear")
METHOD: Final = "attribution@1"
LOOKBACK: Final = timedelta(days=30)
DEFAULT_LINEAR_COVERAGE: Final = 60
LIMITATIONS: Final = (
    "Only the touchpoints the brand's systems sent with each order count; visits they did "
    "not record are not seen.",
    "Attributed revenue is not incremental revenue: it says which touchpoints came before "
    "an order, not that the order would not have happened without them.",
    "Orders with no touchpoint in the 30 days before them are unattributed, not spread over "
    "the others.",
    "Platform-reported conversions are counted by each platform's own rules and are never "
    "added to these numbers or to each other.",
)


@dataclass(frozen=True)
class TouchpointIn:
    occurred_at: datetime
    touch: utm.Touch


def shares(model: Model, eligible: int) -> list[tuple[int, int, int]]:
    """(index among the eligible, oldest first; numerator; denominator)."""
    if eligible == 0:
        return []
    if model == "first_touch":
        return [(0, 1, 1)]
    if model == "last_touch":
        return [(eligible - 1, 1, 1)]
    return [(i, 1, eligible) for i in range(eligible)]


def split(amount: int, parts: Sequence[tuple[int, int]]) -> list[int]:
    """``amount`` minor units split by fractions that add up to one: whole units, the
    remainder to the largest fractional parts first (then the earliest), so they add up to
    ``amount`` exactly."""
    if len(parts) == 1:
        # The common case (first and last touch): the same result in whole numbers.
        ((n, d),) = parts
        whole_one = amount * n // d
        return [whole_one + 1 if amount - whole_one > 0 else whole_one]
    exact = [Decimal(amount) * n / d for n, d in parts]
    whole = [int(x.to_integral_value(rounding="ROUND_FLOOR")) for x in exact]
    left = amount - sum(whole)
    order = sorted(range(len(parts)), key=lambda i: (-(exact[i] - whole[i]), i))
    for i in order[: max(left, 0)]:
        whole[i] += 1
    return whole


def rows(
    ctx: OrgContext,
    brand_id: UUID,
    order_id: UUID,
    ordered_at: datetime,
    touchpoints: Sequence[TouchpointIn],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """A new order's touchpoint rows (oldest first) and each model's share rows, as column
    values: ``record`` stores one order's, ``mos.commerce.ingest`` a whole batch's at once
    (touchpoints first, then the shares that name them)."""
    ordered = sorted(touchpoints, key=lambda t: t.occurred_at)
    points: list[dict[str, object]] = []
    for position, t in enumerate(ordered):
        points.append(
            {
                "id": uuid7(),
                "organization_id": ctx.org_id,
                "brand_id": brand_id,
                "order_id": order_id,
                "position": position,
                "occurred_at": t.occurred_at,
                "utm_source": t.touch.source,
                "utm_medium": t.touch.medium,
                "utm_campaign": t.touch.campaign,
                "utm_content": t.touch.content,
                "utm_term": t.touch.term,
                "click_id_kind": t.touch.click_id_kind,
                "click_id": t.touch.click_id,
                "channel": t.touch.channel,
                "campaign_ref": t.touch.campaign_ref,
                "content_ref": t.touch.content_ref,
            }
        )
    eligible = [
        p
        for p, t in zip(points, ordered, strict=True)
        if ordered_at - LOOKBACK <= t.occurred_at <= ordered_at
    ]
    records: list[dict[str, object]] = []
    for model in MODELS:
        for index, num, den in shares(model, len(eligible)):
            records.append(
                {
                    "id": uuid7(),
                    "organization_id": ctx.org_id,
                    "brand_id": brand_id,
                    "order_id": order_id,
                    "touchpoint_id": eligible[index]["id"],
                    "model": model,
                    "share_num": num,
                    "share_den": den,
                    "method": METHOD,
                    "lookback_days": LOOKBACK.days,
                }
            )
    return points, records


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    order: CustomerOrder,
    touchpoints: Sequence[TouchpointIn],
) -> int:
    """Store a new order's touchpoints (oldest first) and each model's shares. Returns how
    many touchpoints were eligible."""
    points, records = rows(ctx, order.brand_id, order.id, order.ordered_at, touchpoints)
    session.add_all([OrderTouchpoint(**p) for p in points])
    # No ORM relationship orders the inserts: touchpoints go first.
    await session.flush()
    session.add_all([AttributionRecord(**r) for r in records])
    await session.flush()
    return len({r["touchpoint_id"] for r in records})


# --- settings ------------------------------------------------------------------------------


async def linear_min_coverage(session: AsyncSession, brand_id: UUID) -> int:
    found = await session.scalar(
        select(AttributionSetting.linear_min_coverage_percent).where(
            AttributionSetting.brand_id == brand_id
        )
    )
    return DEFAULT_LINEAR_COVERAGE if found is None else int(found)


async def set_linear_min_coverage(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, percent: int
) -> int:
    if not 0 <= percent <= 100:
        raise ValueError("a share of orders is 0 to 100 percent")
    row = await session.scalar(
        select(AttributionSetting).where(AttributionSetting.brand_id == brand_id).with_for_update()
    )
    before = None if row is None else row.linear_min_coverage_percent
    if row is None:
        row = AttributionSetting(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            linear_min_coverage_percent=percent,
            updated_by=ctx.user_id,
        )
        session.add(row)
    else:
        row.linear_min_coverage_percent = percent
        row.updated_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "commerce.attribution_setting_changed",
        "brand",
        brand_id,
        {"linear_min_coverage_percent": {"before": before, "after": percent}},
    )
    return percent


# --- reports -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Credit:
    key: str | None
    currency: str
    credited_minor: int
    orders: int


@dataclass
class Report:
    model: Model
    start: datetime
    end: datetime
    realm: str
    orders: int
    orders_with_touchpoints: int
    coverage_percent: Decimal | None
    linear_min_coverage_percent: int
    status: Literal["ok", "unavailable"] = "ok"
    reason: str | None = None
    method: str = METHOD
    lookback_days: int = LOOKBACK.days
    classification: Literal["calculated", "unavailable"] = "calculated"
    by_channel: list[Credit] = field(default_factory=list)
    by_campaign: list[Credit] = field(default_factory=list)
    unattributed: list[Credit] = field(default_factory=list)
    limitations: tuple[str, ...] = LIMITATIONS


def _unavailable(report: Report, reason: str) -> Report:
    report.status, report.reason, report.classification = "unavailable", reason, "unavailable"
    report.by_channel, report.by_campaign, report.unattributed = [], [], []
    return report


_Parts = list[tuple[int, int, str, UUID | None]]


async def _orders(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    realm: str,
    refunds_before: datetime | None = None,
) -> list[tuple[UUID, str, int, int | None]]:
    """The window's counted orders: id, currency, net value after the refunds made before
    ``refunds_before`` (as the sales totals count them), kept margin."""
    rows = await session.execute(
        select(
            CustomerOrder.id,
            CustomerOrder.currency,
            CustomerOrder.value_minor - refunded_by(refunds_before),
            kept_margin(refunded_by(refunds_before)),
        ).where(
            CustomerOrder.brand_id == brand_id,
            CustomerOrder.data_realm == realm,
            CustomerOrder.ordered_at >= start,
            CustomerOrder.ordered_at < end,
            counted(),
        )
    )
    return [(oid, currency, int(net), margin) for oid, currency, net, margin in rows.all()]


async def _credits(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    models: Sequence[Model],
    realm: str,
) -> dict[Model, dict[UUID, _Parts]]:
    """Each model's shares of the window's orders, per order, oldest touchpoint first: one
    query for all the models."""
    rows = await session.execute(
        select(
            AttributionRecord.model,
            AttributionRecord.order_id,
            AttributionRecord.share_num,
            AttributionRecord.share_den,
            OrderTouchpoint.channel,
            OrderTouchpoint.campaign_ref,
        )
        .join(OrderTouchpoint, OrderTouchpoint.id == AttributionRecord.touchpoint_id)
        .join(CustomerOrder, CustomerOrder.id == AttributionRecord.order_id)
        .where(
            AttributionRecord.brand_id == brand_id,
            AttributionRecord.model.in_(models),
            # Lets the window's index on orders serve the join (the records alone span all
            # of the brand's history).
            CustomerOrder.brand_id == brand_id,
            CustomerOrder.data_realm == realm,
            CustomerOrder.ordered_at >= start,
            CustomerOrder.ordered_at < end,
            counted(),
        )
        .order_by(AttributionRecord.order_id, OrderTouchpoint.position)
    )
    out: dict[Model, dict[UUID, _Parts]] = {m: defaultdict(list) for m in models}
    for model, order_id, num, den, channel, campaign_ref in rows.all():
        out[cast(Model, model)][order_id].append((num, den, channel, campaign_ref))
    return out


async def report(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: Model,
    *,
    realm: str = "live",
    refunds_before: datetime | None = None,
) -> Report:
    """Revenue per channel and per our campaign under one model, for orders placed in
    ``[start, end)``."""
    found = await reports(
        session, brand_id, start, end, (model,), realm=realm, refunds_before=refunds_before
    )
    return found[model]


async def reports(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    models: Sequence[Model] = MODELS,
    *,
    realm: str = "live",
    refunds_before: datetime | None = None,
) -> dict[Model, Report]:
    """``report`` for several models over one window, reading the orders and the shares
    once."""
    orders = await _orders(session, brand_id, start, end, realm, refunds_before)
    credits = await _credits(session, brand_id, start, end, models, realm)
    minimum = await linear_min_coverage(session, brand_id)
    return {m: _report(m, start, end, realm, orders, credits[m], minimum) for m in models}


def _report(
    model: Model,
    start: datetime,
    end: datetime,
    realm: str,
    orders: Sequence[tuple[UUID, str, int, int | None]],
    by_order: dict[UUID, _Parts],
    minimum: int,
) -> Report:
    touched = sum(1 for o in orders if o[0] in by_order)
    coverage = (
        (Decimal(touched * 100) / len(orders)).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
        if orders
        else None
    )
    out = Report(model, start, end, realm, len(orders), touched, coverage, minimum)
    if not orders:
        return _unavailable(out, "No orders from your own shop in this period.")
    if touched == 0:
        return _unavailable(out, "No order in these days came with a visit we can trace.")
    if model == "linear" and touched * 100 < minimum * len(orders):
        return _unavailable(
            out,
            f"Only {coverage}% of orders came with a visit we can trace; shared equally is "
            f"shown from {minimum}%.",
        )
    channel_sum: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    campaign_sum: dict[tuple[str | None, str], list[int]] = defaultdict(lambda: [0, 0])
    loose: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for order_id, currency, net, _ in orders:
        parts = by_order.get(order_id)
        if not parts:
            loose[currency][0] += int(net)
            loose[currency][1] += 1
            continue
        amounts = split(int(net), [(n, d) for n, d, _, _ in parts])
        channels_seen: set[str] = set()
        campaigns_seen: set[str | None] = set()
        for amount, (_, _, channel, campaign_ref) in zip(amounts, parts, strict=True):
            channel_sum[(channel, currency)][0] += amount
            if channel not in channels_seen:
                channel_sum[(channel, currency)][1] += 1
                channels_seen.add(channel)
            if campaign_ref is not None:
                key = str(campaign_ref)
                campaign_sum[(key, currency)][0] += amount
                if key not in campaigns_seen:
                    campaign_sum[(key, currency)][1] += 1
                    campaigns_seen.add(key)
    out.by_channel = sorted(
        (Credit(c, cur, v[0], v[1]) for (c, cur), v in channel_sum.items()),
        key=lambda c: (c.currency, -c.credited_minor, c.key or ""),
    )
    out.by_campaign = sorted(
        (Credit(c, cur, v[0], v[1]) for (c, cur), v in campaign_sum.items()),
        key=lambda c: (c.currency, -c.credited_minor, c.key or ""),
    )
    out.unattributed = [Credit(None, cur, v[0], v[1]) for cur, v in sorted(loose.items())]
    return out


@dataclass(frozen=True)
class CampaignCredit:
    """What one of our campaigns was credited under one model, in one currency: its share
    of each order's net value (after refunds) and, over the orders that came with one, of
    their margin."""

    campaign_ref: UUID
    currency: str
    credited_minor: int
    margin_minor: int
    orders: int
    orders_without_margin: int


async def by_campaign(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: Model,
    *,
    realm: str = "live",
    refunds_before: datetime | None = None,
) -> list[CampaignCredit]:
    """Sales and margin credited to our campaigns (touchpoints tagged ``mos-<uuid>``) for
    orders placed in ``[start, end)``, split by the same shares as ``report``. A campaign
    with no credited order is not listed; the caller says why a value is missing."""
    orders = await _orders(session, brand_id, start, end, realm, refunds_before)
    if not orders:
        return []
    credits = await _credits(session, brand_id, start, end, (model,), realm)
    return _campaign_credits(orders, credits[model])


async def report_and_campaigns(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: Model,
    *,
    realm: str = "live",
    refunds_before: datetime | None = None,
) -> tuple[Report, list[CampaignCredit]]:
    """``report`` and, when it is ``ok``, ``by_campaign`` for one model and window, reading
    the orders and the shares once."""
    orders = await _orders(session, brand_id, start, end, realm, refunds_before)
    by_order = (await _credits(session, brand_id, start, end, (model,), realm))[model]
    minimum = await linear_min_coverage(session, brand_id)
    found = _report(model, start, end, realm, orders, by_order, minimum)
    if found.status != "ok":
        return found, []
    return found, _campaign_credits(orders, by_order)


def _campaign_credits(
    orders_in: Sequence[tuple[UUID, str, int, int | None]], by_order: dict[UUID, _Parts]
) -> list[CampaignCredit]:
    orders = {oid: (currency, net, margin) for oid, currency, net, margin in orders_in}
    # [credited, margin, orders, orders without margin] per (campaign, currency).
    sums: dict[tuple[UUID, str], list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for order_id, parts in by_order.items():
        if order_id not in orders or not any(c is not None for _, _, _, c in parts):
            continue
        currency, net, margin = orders[order_id]
        shares = [(n, d) for n, d, _, _ in parts]
        amounts = split(net, shares)
        margins = split(margin, shares) if margin is not None else [0] * len(parts)
        seen: set[UUID] = set()
        for amount, kept, (_, _, _, campaign_ref) in zip(amounts, margins, parts, strict=True):
            if campaign_ref is None:
                continue
            line = sums[(campaign_ref, currency)]
            line[0] += amount
            line[1] += kept
            if campaign_ref not in seen:
                seen.add(campaign_ref)
                line[2] += 1
                line[3] += 1 if margin is None else 0
    return [
        CampaignCredit(ref, currency, v[0], v[1], v[2], v[3])
        for (ref, currency), v in sorted(sums.items(), key=lambda kv: (str(kv[0][0]), kv[0][1]))
    ]


@dataclass(frozen=True)
class ContentCredit:
    """What one touchpoint value (``utm_content``, such as a tracked link's code) was
    credited under one model, in one currency: its share of each order's net value (after
    refunds), and the orders it had a share of."""

    content: str
    currency: str
    credited_minor: int
    orders: int


async def by_content(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    model: Model,
    contents: Sequence[str],
    *,
    realm: str = "live",
    refunds_before: datetime | None = None,
) -> list[ContentCredit]:
    """Sales credited to the touchpoints whose ``utm_content`` is one of ``contents``, for
    orders placed in ``[start, end)``, split by the same shares as ``report`` (each order's
    whole set of shares is split, so the amounts add up as they do there). A value with no
    credited order is not listed."""
    wanted = set(contents)
    if not wanted:
        return []
    orders = {
        oid: (currency, net)
        for oid, currency, net, _ in await _orders(
            session, brand_id, start, end, realm, refunds_before
        )
    }
    if not orders:
        return []
    rows = await session.execute(
        select(
            AttributionRecord.order_id,
            AttributionRecord.share_num,
            AttributionRecord.share_den,
            OrderTouchpoint.utm_content,
        )
        .join(OrderTouchpoint, OrderTouchpoint.id == AttributionRecord.touchpoint_id)
        .where(
            AttributionRecord.brand_id == brand_id,
            AttributionRecord.model == model,
            AttributionRecord.order_id.in_(list(orders)),
        )
        .order_by(AttributionRecord.order_id, OrderTouchpoint.position)
    )
    parts: dict[UUID, list[tuple[int, int, str | None]]] = defaultdict(list)
    for order_id, num, den, content in rows.all():
        parts[order_id].append((num, den, content))
    sums: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for order_id, shares in parts.items():
        if not any(c in wanted for _, _, c in shares):
            continue
        currency, net = orders[order_id]
        amounts = split(net, [(n, d) for n, d, _ in shares])
        seen: set[str] = set()
        for amount, (_, _, content) in zip(amounts, shares, strict=True):
            if content not in wanted or content is None:
                continue
            line = sums[(content, currency)]
            line[0] += amount
            if content not in seen:
                seen.add(content)
                line[1] += 1
    return [
        ContentCredit(content, currency, v[0], v[1])
        for (content, currency), v in sorted(sums.items())
    ]
