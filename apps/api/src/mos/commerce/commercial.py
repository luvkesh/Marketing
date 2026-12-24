"""A brand's money in one window (backlog 7.7.1): ad spend, first-party sales, and the ratios
between them, every number from the versioned KPI registry and computed when read.

- **Ad spend** (``ad_spend@1``): what the brand's ad accounts reported per day
  (``mos.budget.spend``), confirmed once a platform stops restating a day, an estimate until
  then (the value is provisional while any day is an estimate). Money actually charged, so
  it adds across platforms within one currency.
- **Sales** (``first_party_revenue@1``): the brand's own orders placed in the window, net of
  the refunds received (``mos.commerce.api.revenue``).
- **MER** (``mer@1``): sales over marketing cost, ad spend only here (``COST_SCOPE``).
- **AI cost** (``ai_cost@1``): what the brand's AI calls cost (``mos.model_gateway.costs``, the
  ``model_usage`` ledger), live numbers only: sample data never pays for AI.
- **CAC** (``cac@1``): the cost of winning a customer over the customers whose first order we
  have is in the window. Its cost is ad spend plus AI cost (``CAC_COST_SCOPE``, OD-11 decided
  by the owner on 2026-12-18). AI is billed in its price table's currency (US dollars): when
  that is not the ad spend's currency the two are not converted, and the AI part is its own
  value (``cac_ai``, AI cost per new customer) beside ``cac`` (ad spend per new customer).
- **ROAS** (``first_party_roas@1``): sales credited by one attribution model (first touch,
  last touch, linear; ``mos.commerce.attribution``) to the ad channels that spent, over what
  they spent, overall and per channel. Never the platforms' own conversion counts, which stay
  per platform (P7 exit 4).
- **Left after costs** (``contribution_after_ad_spend@1``): the orders' margin after refunds
  (a refund takes its share of the order's margin) less ad spend, only when every order has
  a margin.

Every value names its model and window in its context. Missing or zero inputs give
``unavailable`` with the reason, never zero. There is no exchange rate: amounts are per
currency, and the ratios are only given when sales and spend are in one currency. Demo and
live never mix: one realm per summary.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.budget import spend as budget_spend
from mos.commerce import attribution
from mos.commerce.models import CustomerOrder, counted
from mos.core.money import exponent
from mos.core.timezones import known_zone
from mos.measurement.engine import InputRow, calculate, unavailable
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.values import MetricValue
from mos.model_gateway import costs as model_costs

WINDOWS: Final = (7, 30, 90)
# MER and what is left after costs: ad spend only.
COST_SCOPE: Final = "ad_spend"
COST_SCOPE_NOTE: Final = (
    "Marketing cost here is ad spend only: AI, people, agencies, tools and message fees are "
    "not counted."
)
# OD-11, decided by the owner on 2026-12-18: the cost of winning a customer is ad spend plus
# AI token use.
CAC_COST_SCOPE: Final = "ad_spend_and_ai"
CAC_COST_NOTE: Final = (
    "The cost of winning a customer counts ad spend and the brand's AI use; people, agencies, "
    "tools and message fees are not counted."
)
NANOS: Final = 9
NO_ATTRIBUTION: Final = "none (all first-party sales)"
LIMITATIONS: Final = (
    "Ad spend days are each ad account's own days; sales days are the brand's.",
    "Amounts in different currencies are never added or converted; ratios need sales and "
    "ad spend in one currency.",
    COST_SCOPE_NOTE,
    CAC_COST_NOTE,
    "AI cost is what the brand's AI calls cost at the published prices; calls made for the "
    "whole organization, without a brand, are not in it, and sample numbers count none.",
    "Sales credited to an ad channel come from the visits sent with each order (its click id "
    "or tags); they are not incremental sales, which need an experiment.",
    "The platforms' own conversion counts are never used here or added together.",
)


@dataclass(frozen=True)
class Window:
    days: int
    first: date
    last: date
    time_zone: str

    @property
    def start(self) -> datetime:
        return datetime.combine(self.first, time(), ZoneInfo(self.time_zone))

    @property
    def end(self) -> datetime:
        return datetime.combine(self.last + timedelta(days=1), time(), ZoneInfo(self.time_zone))

    @property
    def label(self) -> str:
        return f"{self.first.isoformat()}..{self.last.isoformat()} ({self.time_zone})"


def window(days: int, time_zone: str, now: datetime, last_day: date | None = None) -> Window:
    """The ``days`` full days ending ``last_day`` (yesterday in the brand's zone by default)."""
    if days not in WINDOWS:
        raise ValueError(f"days is one of {', '.join(str(d) for d in WINDOWS)}")
    last = last_day or now.astimezone(known_zone(time_zone)).date() - timedelta(days=1)
    return Window(days, last - timedelta(days=days - 1), last, time_zone)


@dataclass(frozen=True)
class SpendLine:
    currency: str
    value: MetricValue
    confirmed_minor: int
    estimated_minor: int
    by_channel: list[budget_spend.ChannelSpend]


@dataclass(frozen=True)
class RevenueLine:
    currency: str
    value: MetricValue
    orders: int
    gross_minor: int
    refunded_minor: int
    net_minor: int
    margin_minor: int | None
    orders_with_margin: int


@dataclass(frozen=True)
class ChannelRoas:
    channel: str
    value: MetricValue


@dataclass(frozen=True)
class Roas:
    model: attribution.Model
    method: str
    lookback_days: int
    value: MetricValue
    by_channel: list[ChannelRoas]
    coverage_percent: str | None


@dataclass(frozen=True)
class AiCostLine:
    currency: str
    value: MetricValue
    cost_nanos: int
    cost_minor: int
    calls: int


@dataclass(frozen=True)
class Customers:
    new: int
    returning: int
    orders_without_customer: int


@dataclass
class Summary:
    window: Window
    realm: str
    cost_scope: str
    currencies: list[str]
    spend: list[SpendLine]
    revenue: list[RevenueLine]
    mer: MetricValue
    cac: MetricValue
    customers: Customers
    contribution: MetricValue
    roas: list[Roas]
    ai_cost: list[AiCostLine] = field(default_factory=list)
    # The AI part of the cost of winning a customer, when AI is billed in another currency.
    cac_ai: MetricValue | None = None
    cac_cost_scope: str = CAC_COST_SCOPE
    limitations: tuple[str, ...] = LIMITATIONS
    notes: list[str] = field(default_factory=list)


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key, 1)
    assert kpi is not None  # noqa: S101 - shipped with the registry
    return kpi


def _context(win: Window, model: str, **extra: str) -> dict[str, str]:
    return {"window": win.label, "model": model, **extra}


def _finish(value: MetricValue, win: Window, realm: str, provisional: bool = False) -> MetricValue:
    value.period = (win.first, win.last)
    value.data_realm = realm
    value.provisional = provisional and value.status == "ok"
    return value


def _none(key: str, reason: str, win: Window, realm: str, context: dict[str, str]) -> MetricValue:
    return _finish(unavailable(_kpi(key), reason, [], context), win, realm)


async def _customers(session: AsyncSession, brand_id: UUID, win: Window, realm: str) -> Customers:
    """Customers with an order in the window: new when their first order we have (any time)
    is in it."""
    o = CustomerOrder
    in_window = (
        o.brand_id == brand_id,
        o.data_realm == realm,
        o.ordered_at >= win.start,
        o.ordered_at < win.end,
        counted(),
    )
    without = await session.scalar(select(func.count()).where(*in_window, o.customer_ref.is_(None)))
    seen = select(o.customer_ref).where(*in_window, o.customer_ref.is_not(None)).distinct()
    firsts = (
        await session.execute(
            select(o.customer_ref, func.min(o.ordered_at))
            .where(
                o.brand_id == brand_id,
                o.data_realm == realm,
                o.customer_ref.in_(seen),
                counted(),
            )
            .group_by(o.customer_ref)
        )
    ).all()
    new = sum(1 for _, first in firsts if first >= win.start)
    return Customers(new, len(firsts) - new, int(without or 0))


def _minor(nanos: int, currency: str) -> int:
    per_minor: int = pow(10, NANOS - exponent(currency))
    return (nanos + per_minor // 2) // per_minor


async def _ai_cost(
    session: AsyncSession, brand_id: UUID, win: Window, realm: str
) -> list[AiCostLine]:
    """The brand's AI calls in the window, per currency. Sample (demo) numbers count none:
    the calls are real money, the customers are not."""
    if realm != "live":
        return []
    found = await model_costs.report(
        session, win.start, win.end, "brand", brand_ids=frozenset({brand_id})
    )
    lines = []
    for t in found.totals:
        minor = _minor(t.cost_nanos, t.currency)
        value = calculate(
            _kpi("ai_cost"),
            [InputRow({"ai_cost": minor}, currency=t.currency)],
            _context(win, "the brand's AI calls at the published prices"),
        )
        lines.append(
            AiCostLine(t.currency, _finish(value, win, realm), t.cost_nanos, minor, t.generations)
        )
    return lines


async def summary(
    session: AsyncSession,
    brand_id: UUID,
    win: Window,
    *,
    realm: Literal["live", "demo", "test"] = "live",
) -> Summary:
    # The module's public reads (imported here: mos.commerce.api offers this summary too).
    from mos.commerce import api as commerce

    spent = await budget_spend.by_channel(session, brand_id, win.first, win.last, realm=realm)
    sales = await commerce.revenue(session, brand_id, win.start, win.end, realm=realm)
    customers = await _customers(session, brand_id, win, realm)
    ai_lines = await _ai_cost(session, brand_id, win, realm)
    reports = {
        m: await commerce.attribution_report(session, brand_id, win.start, win.end, m, realm=realm)
        for m in attribution.MODELS
    }

    spend_lines = []
    for currency in sorted({s.currency for s in spent}):
        mine = [s for s in spent if s.currency == currency]
        rows = [
            InputRow({"ad_spend": s.total_minor}, channel=s.channel, currency=currency)
            for s in mine
        ]
        value = calculate(_kpi("ad_spend"), rows, _context(win, "as reported by the ad platforms"))
        estimated = sum(s.estimated_minor for s in mine)
        if estimated:
            open_days = max(s.estimated_days for s in mine)
            value.notes.append(
                f"Up to {open_days} of the days are still the platforms' estimate and may change."
            )
        spend_lines.append(
            SpendLine(
                currency,
                _finish(value, win, realm, provisional=estimated > 0),
                sum(s.confirmed_minor for s in mine),
                estimated,
                mine,
            )
        )
    revenue_lines = []
    for r in sales:
        value = calculate(
            _kpi("first_party_revenue"),
            [InputRow({"first_party_revenue": r.net_minor}, currency=r.currency)],
            _context(win, NO_ATTRIBUTION),
        )
        if r.refunded_minor:
            value.notes.append("Net of the refunds received for these orders.")
        revenue_lines.append(
            RevenueLine(
                r.currency,
                _finish(value, win, realm),
                r.orders,
                r.gross_minor,
                r.refunded_minor,
                r.net_minor,
                r.margin_minor,
                r.orders_with_margin,
            )
        )

    currencies = sorted({s.currency for s in spend_lines} | {r.currency for r in revenue_lines})
    provisional = any(s.value.provisional for s in spend_lines)
    cost = _context(win, NO_ATTRIBUTION, cost_scope=COST_SCOPE)
    # Why no ratio can be given, before any formula runs (plain words, not the engine's).
    # No spend at all is said first: that is what is missing, whatever the sales' currencies.
    mixed = (
        f"Sales or ad spend are in more than one currency ({', '.join(currencies)}); "
        "no exchange rate is used, so they are not divided."
        if len(currencies) > 1
        else None
    )
    why: str | None = None
    if not spend_lines:
        why = "No ad spend was recorded for these days."
    elif mixed is not None:
        why = mixed
    elif spend_lines[0].confirmed_minor + spend_lines[0].estimated_minor == 0:
        why = "The ads spent nothing on these days, so there is nothing to divide by."
    spend_minor = (
        spend_lines[0].confirmed_minor + spend_lines[0].estimated_minor if spend_lines else 0
    )
    one_currency = currencies[0] if len(currencies) == 1 else None
    line = revenue_lines[0] if revenue_lines and why is None else None

    def ratio(key: str, values: dict[str, int | None], context: dict[str, str]) -> MetricValue:
        value = calculate(_kpi(key), [InputRow(values, currency=one_currency)], context)
        value.notes.append(COST_SCOPE_NOTE)
        return _finish(value, win, realm, provisional)

    if why is not None:
        mer = _none("mer", why, win, realm, cost)
    elif line is None:
        mer = _none("mer", "No orders from your own shop in these days.", win, realm, cost)
    else:
        mer = ratio(
            "mer", {"total_revenue": line.net_minor, "total_marketing_spend": spend_minor}, cost
        )

    # The cost of winning a customer: ad spend plus AI use (OD-11). AI billed in another
    # currency than the ads is not converted: it is its own value, AI cost per new customer.
    ai_same = next((a for a in ai_lines if a.currency == one_currency), None)
    ai_other = [a for a in ai_lines if a.currency != one_currency and a.cost_minor > 0]
    with_ai = ai_same is not None and ai_same.cost_minor > 0
    cac_scope = CAC_COST_SCOPE if with_ai else COST_SCOPE
    cac_context = _context(win, NO_ATTRIBUTION, cost_scope=cac_scope)

    def per_customer(costs: int, currency: str | None, context: dict[str, str]) -> MetricValue:
        value = calculate(
            _kpi("cac"),
            [
                InputRow(
                    {"acquisition_costs": costs, "new_customers": customers.new}, currency=currency
                )
            ],
            context,
        )
        value.notes.append(CAC_COST_NOTE)
        value.notes.append(
            "A customer is new when their first order we have is in these days; orders from "
            "before your systems sent them are not seen."
        )
        if customers.orders_without_customer:
            value.notes.append(
                f"{customers.orders_without_customer} order without a customer is not counted."
                if customers.orders_without_customer == 1
                else f"{customers.orders_without_customer} orders without a customer are not "
                "counted."
            )
        return value

    who: str | None = None
    if mixed is not None:
        who = mixed
    elif not sales:
        who = "No orders from your own shop in these days."
    elif customers.new == 0:
        who = (
            "No order in these days names its customer, so new customers cannot be counted."
            if customers.new + customers.returning == 0
            else "No new customers in these days: every customer had ordered before."
        )
    if why is not None and not with_ai:
        cac = _none("cac", why, win, realm, cac_context)
    elif who is not None:
        cac = _none("cac", who, win, realm, cac_context)
    else:
        ai_minor = ai_same.cost_minor if ai_same is not None else 0
        cac = per_customer(spend_minor + ai_minor, one_currency, cac_context)
        if with_ai:
            cac.notes.append("Counts ad spend and AI cost, both in this currency.")
        elif ai_other:
            billed = ", ".join(a.currency for a in ai_other)
            cac.notes.append(
                f"Ad spend only: AI is billed in {billed}, shown on its own and not converted."
            )
        elif realm == "demo":
            # Sample numbers leave AI out (it is real money), not because there was none.
            cac.notes.append("Sample numbers count no AI use: it is real money.")
        else:
            cac.notes.append("No AI use was recorded for this brand in these days.")
        cac = _finish(cac, win, realm, provisional)

    cac_ai: MetricValue | None = None
    if who is None and ai_other:
        ai = ai_other[0]
        cac_ai = per_customer(
            ai.cost_minor, ai.currency, _context(win, NO_ATTRIBUTION, cost_scope="ai")
        )
        cac_ai.notes.append(
            f"AI cost per new customer, in {ai.currency}: not converted or added to ad spend "
            "in another currency."
        )
        cac_ai = _finish(cac_ai, win, realm)

    if why is not None:
        contribution = _none("contribution_after_ad_spend", why, win, realm, cost)
    elif line is None:
        contribution = _none(
            "contribution_after_ad_spend",
            "No orders from your own shop in these days.",
            win,
            realm,
            cost,
        )
    elif line.margin_minor is None:
        contribution = _none(
            "contribution_after_ad_spend",
            f"A margin is not given for every order ({line.orders_with_margin} of "
            f"{line.orders} have one).",
            win,
            realm,
            cost,
        )
    else:
        contribution = ratio(
            "contribution_after_ad_spend",
            {"order_margin": line.margin_minor, "ad_spend": spend_minor},
            cost,
        )

    roas = []
    paid = {s.channel: s.total_minor for s in spend_lines[0].by_channel} if spend_lines else {}
    for model, found in reports.items():
        context = _context(
            win,
            model,
            attribution_model=model,
            attribution_window=f"{found.lookback_days} days before each order",
            method=found.method,
        )
        coverage = None if found.coverage_percent is None else str(found.coverage_percent)
        reason = (found.reason or "Unavailable").rstrip(".")
        blocked = why or (None if found.status == "ok" else f"{reason[:1].upper()}{reason[1:]}.")
        if blocked is not None:
            value = _none("first_party_roas", blocked, win, realm, context)
            roas.append(Roas(model, found.method, found.lookback_days, value, [], coverage))
            continue
        credited = {c.key: c.credited_minor for c in found.by_channel if c.currency == one_currency}

        def roas_rows(
            channels: list[str], credited: dict[str | None, int] = credited
        ) -> list[InputRow]:
            return [
                InputRow(
                    {
                        # The report covers every order: a channel credited nothing got 0.
                        "first_party_attributed_revenue": credited.get(c, 0),
                        "ad_spend": paid[c],
                    },
                    channel=c,
                    currency=one_currency,
                )
                for c in channels
            ]

        def one(channels: list[str], context: dict[str, str] = context) -> MetricValue:
            value = calculate(_kpi("first_party_roas"), roas_rows(channels), context)
            if value.status != "ok" and sum(paid[c] for c in channels) == 0:
                value.reason = (
                    "The ads spent nothing on these days, so there is nothing to divide by."
                )
            return _finish(value, win, realm, provisional)

        by_channel = [ChannelRoas(c, one([c])) for c in sorted(paid)]
        roas.append(
            Roas(model, found.method, found.lookback_days, one(sorted(paid)), by_channel, coverage)
        )

    return Summary(
        win,
        realm,
        COST_SCOPE,
        currencies,
        spend_lines,
        revenue_lines,
        mer,
        cac,
        customers,
        contribution,
        roas,
        ai_lines,
        cac_ai,
    )
