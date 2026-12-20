"""The brand's money in one window against the window just before it (money comparisons),
method ``compare@1`` over two ``commercial.summary`` reads.

Each row is one figure of the summary (ad spend, sales after refunds and orders per
currency, AI cost, MER, the cost of winning a customer, what is left after ad spend, ROAS
per attribution model) for both windows, with the change in percent from
``mos.measurement.comparison``. Nothing is converted between currencies: a figure in a
currency only one window has is unavailable in the other, never zero. Spend rows are not
judged good or bad: more spend can be the plan.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import commercial
from mos.measurement import comparison
from mos.measurement.registry import registry
from mos.measurement.values import MetricValue

# Figures whose rise or fall is not good or bad by itself.
NEUTRAL: Final = frozenset({"ad_spend", "ai_cost"})


@dataclass(frozen=True)
class Row:
    key: str
    kind: str
    currency: str | None
    now: MetricValue
    before: MetricValue
    change: comparison.Change


@dataclass(frozen=True)
class Compared:
    now: commercial.Window
    before: commercial.Window
    realm: str
    rows: list[Row]


def previous(win: commercial.Window) -> commercial.Window:
    last = win.first - timedelta(days=1)
    return commercial.Window(win.days, last - timedelta(days=win.days - 1), last, win.time_zone)


def _missing(
    kpi: str, unit: str, currency: str | None, win: commercial.Window, realm: str, reason: str
) -> MetricValue:
    return MetricValue(
        kpi=kpi,
        version=1,
        status="unavailable",
        value=None,
        unit=unit,
        currency=currency,
        classification="unavailable",
        reason=reason,
        period=(win.first, win.last),
        data_realm=realm,
    )


def _orders(count: int, currency: str, win: commercial.Window, realm: str) -> MetricValue:
    return MetricValue(
        kpi="orders",
        version=1,
        status="ok",
        value=str(count),
        unit="count",
        currency=None,
        classification="measured",
        context={"window": win.label, "currency": currency},
        period=(win.first, win.last),
        data_realm=realm,
    )


def _figures(found: commercial.Summary) -> dict[str, tuple[str, str | None, MetricValue]]:
    """Every compared figure by its row key: (kind, currency, value)."""
    out: dict[str, tuple[str, str | None, MetricValue]] = {}
    for s in found.spend:
        out[f"spend:{s.currency}"] = ("spend", s.currency, s.value)
    for r in found.revenue:
        out[f"sales:{r.currency}"] = ("sales", r.currency, r.value)
        out[f"orders:{r.currency}"] = (
            "orders",
            r.currency,
            _orders(r.orders, r.currency, found.window, found.realm),
        )
    for a in found.ai_cost:
        out[f"ai:{a.currency}"] = ("ai", a.currency, a.value)
    out["mer"] = ("mer", None, found.mer)
    out["cac"] = ("cac", None, found.cac)
    out["contribution"] = ("contribution", None, found.contribution)
    for roas in found.roas:
        out[f"roas:{roas.model}"] = ("roas", None, roas.value)
    return out


ORDER: Final = ("sales", "orders", "spend", "ai", "mer", "roas", "cac", "contribution")


def compare_summaries(now: commercial.Summary, before: commercial.Summary) -> list[Row]:
    a, b = _figures(now), _figures(before)
    keys = sorted(a.keys() | b.keys(), key=lambda k: (ORDER.index((a.get(k) or b[k])[0]), k))
    rows = []
    for key in keys:
        kind, currency, sample = a.get(key) or b[key]
        empty = {
            "spend": "No ad spend was recorded for these days.",
            "sales": "No orders from your own shop in these days.",
            "orders": "No orders from your own shop in these days.",
            "ai": "No AI use was recorded for this brand in these days.",
        }.get(kind, "Not available for these days.")
        v_now = (
            a[key][2]
            if key in a
            else _missing(sample.kpi, sample.unit, sample.currency, now.window, now.realm, empty)
        )
        v_before = (
            b[key][2]
            if key in b
            else _missing(
                sample.kpi, sample.unit, sample.currency, before.window, before.realm, empty
            )
        )
        kpi = registry().get(sample.kpi)
        direction: comparison.Direction = (
            "target_range"
            if sample.kpi in NEUTRAL
            else kpi.direction
            if kpi is not None
            else "higher_is_better"
        )
        rows.append(
            Row(key, kind, currency, v_now, v_before, comparison.change(v_now, v_before, direction))
        )
    return rows


async def compare(
    session: AsyncSession,
    brand_id: UUID,
    win: commercial.Window,
    *,
    realm: Literal["live", "demo", "test"] = "live",
) -> Compared:
    earlier = previous(win)
    now = await commercial.summary(session, brand_id, win, realm=realm)
    before = await commercial.summary(session, brand_id, earlier, realm=realm)
    return Compared(win, earlier, realm, compare_summaries(now, before))
