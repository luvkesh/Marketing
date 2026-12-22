"""Demo orders and conversions for a brand on the twins (backlog 7.6.1), so commercial
dashboards have something to show before the brand's own systems send any.

Everything here is ``data_realm='demo'`` and ``source='demo'`` (the database refuses demo
rows in any other realm), badged in the Studio, and never mixed into live numbers: every
read names its realm. The numbers are drawn from a stable hash of the brand, the day and
the order's place in it, so seeding again makes the same orders and changes nothing
(each counted once by its id). Amounts are in the organization's own currency: INR 3,500 to
8,500 a booking, or about as much in another currency (USD 41 to 100, JPY 6,200 to 15,000;
``PER_USD`` holds rough rates for sample prices only, never to convert real money), about one
in twenty refunded in part, a margin of 8 to 18 percent, and a returning customer about
one order in four. About seven orders in ten come with one to three touchpoints from the
ten days before (a Google or Meta ad click, the newsletter, Instagram), the rest with none.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import ingest
from mos.commerce.customers import CustomerIn
from mos.core.db import OrgContext
from mos.core.money import KNOWN_CURRENCIES, exponent
from mos.core.timezones import known_zone
from mos.vault import secrets

MAX_DAYS = 180
CURRENCY = "INR"
# About how many of a currency make one US dollar: only so a sample booking costs about the
# same everywhere (INR 3,500 to 8,500). Never used for real money, which is not converted.
# A currency not listed is priced as if it were worth a dollar.
PER_USD: dict[str, Decimal] = {
    k: Decimal(v)
    for k, v in {
        "INR": "85", "USD": "1", "EUR": "0.95", "GBP": "0.8", "CHF": "0.9", "JPY": "150",
        "CNY": "7.2", "HKD": "7.8", "SGD": "1.35", "AUD": "1.5", "NZD": "1.7", "CAD": "1.4",
        "AED": "3.67", "SAR": "3.75", "QAR": "3.64", "KWD": "0.31", "BHD": "0.38",
        "OMR": "0.385", "JOD": "0.71", "LKR": "300", "NPR": "135", "BDT": "120", "PKR": "280",
        "IDR": "16000", "VND": "25000", "KRW": "1400", "THB": "35", "MYR": "4.5", "PHP": "58",
        "ZAR": "18", "BRL": "5.5", "MXN": "18", "EGP": "50", "NGN": "1500", "KES": "130",
        "TRY": "34", "SEK": "10.5", "NOK": "10.8", "DKK": "7.1", "PLN": "4",
    }.items()
}  # fmt: skip
# Where sample customers came from: a Google or Meta ad click, the newsletter or Instagram.
TOUCHES: tuple[dict[str, str | None], ...] = (
    {"utm_source": "google", "utm_medium": "cpc", "gclid": "x"},
    {"utm_source": "facebook", "utm_medium": "paid_social", "fbclid": "x"},
    {"utm_source": "newsletter", "utm_medium": "email"},
    {"utm_source": "instagram", "utm_medium": "social"},
)


def _unit(*parts: object) -> float:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


@dataclass(frozen=True)
class Seeded:
    orders: ingest.Received
    conversions: ingest.Received


def price(paise: int, currency: str) -> int:
    """An amount in INR paise as about as much in ``currency``'s minor units (at least 1)."""
    if currency == CURRENCY:
        return paise
    rate = PER_USD.get(currency, Decimal(1)) / PER_USD[CURRENCY]
    minor = (Decimal(paise).scaleb(-2) * rate).scaleb(exponent(currency))
    return max(1, int(minor.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)))


def plan(
    brand_id: UUID, days: int, now: datetime, zone: ZoneInfo, currency: str = CURRENCY
) -> tuple[list[ingest.OrderIn], list[ingest.ConversionIn]]:
    """The demo orders and leads of the ``days`` days before today (in the brand's zone),
    in ``currency``."""
    if currency not in KNOWN_CURRENCIES:
        currency = CURRENCY
    # INR keeps its first ids; another currency has its own, so sample orders seeded before
    # the organization changed currency are not "the same order with another value".
    tag = "demo" if currency == CURRENCY else f"demo-{currency.lower()}"
    today = now.astimezone(zone).date()
    orders: list[ingest.OrderIn] = []
    leads: list[ingest.ConversionIn] = []
    for back in range(days, 0, -1):
        day = today - timedelta(days=back)
        for n in range(3 + int(_unit(brand_id, day, "orders") * 10)):

            def u(what: str, n: int = n, day: object = day) -> float:
                return _unit(brand_id, day, n, what)

            at = datetime(day.year, day.month, day.day, 8, tzinfo=zone) + timedelta(
                minutes=int(u("minute") * 14 * 60)
            )
            value = price(350_000 + int(u("value") * 500_000), currency)
            returning = u("returning") < 0.25
            customer = f"demo-{int(u('who') * 40)}" if returning else f"demo-{day}-{n}"
            refunds: tuple[ingest.RefundIn, ...] = ()
            # The first order always carries one, so a demo never shows a refund-free shop
            # (with few orders, one in twenty leaves none about once in a hundred brands).
            if u("refund") < 0.05 or (back == days and n == 0):
                refunds = (
                    ingest.RefundIn(
                        f"{tag}-{day}-{n}-r1",
                        max(1, int(value * (0.2 + 0.8 * u("refund_part")))),
                        min(at + timedelta(days=2), now),
                    ),
                )
            touches: list[ingest.TouchpointRaw] = []
            if u("tagged") < 0.7:
                for t in range(1 + int(u("touches") * 3)):
                    kind = TOUCHES[int(_unit(brand_id, day, n, t, "kind") * len(TOUCHES))]
                    back_minutes = int(_unit(brand_id, day, n, t, "back") * 10 * 24 * 60)
                    params = dict(kind)
                    for click in ("gclid", "fbclid"):
                        if params.get(click):
                            params[click] = f"demo-{click}-{day}-{n}-{t}"
                    touches.append(
                        ingest.TouchpointRaw(at - timedelta(minutes=back_minutes), params)
                    )
            orders.append(
                ingest.OrderIn(
                    f"{tag}-{day}-{n}",
                    at,
                    currency,
                    value,
                    int(value * (0.08 + 0.10 * u("margin"))),
                    CustomerIn(id=customer),
                    refunds,
                    tuple(touches),
                )
            )
        for n in range(int(_unit(brand_id, day, "leads") * 6)):
            at = datetime(day.year, day.month, day.day, 9, tzinfo=zone) + timedelta(
                minutes=int(_unit(brand_id, day, n, "lead_minute") * 12 * 60)
            )
            leads.append(ingest.ConversionIn(f"demo-lead-{day}-{n}", "lead", at))
    return orders, leads


async def seed(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    *,
    days: int,
    time_zone: str,
    now: datetime,
    currency: str = CURRENCY,
) -> Seeded:
    orders, leads = plan(
        brand_id, min(max(days, 1), MAX_DAYS), now, known_zone(time_zone), currency
    )
    made_orders = await ingest.orders(
        session,
        ctx,
        keyring,
        brand_id,
        orders,
        ingest.Received("demo", "demo", imported_by=ctx.user_id),
        now=now,
    )
    made_leads = await ingest.conversions(
        session,
        ctx,
        keyring,
        brand_id,
        leads,
        ingest.Received("demo", "demo", imported_by=ctx.user_id),
        now=now,
    )
    return Seeded(made_orders, made_leads)
