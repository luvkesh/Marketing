"""Demo orders and conversions for a brand on the twins (backlog 7.6.1), so commercial
dashboards have something to show before the brand's own systems send any.

Everything here is ``data_realm='demo'`` and ``source='demo'`` (the database refuses demo
rows in any other realm), badged in the Studio, and never mixed into live numbers: every
read names its realm. The numbers are drawn from a stable hash of the brand, the day and
the order's place in it, so seeding again makes the same orders and changes nothing
(each counted once by its id). Amounts are paise: INR 3,500 to 8,500 a booking, about one
in twenty refunded in part, a margin of 8 to 18 percent, and a returning customer about
one order in four. About seven orders in ten come with one to three touchpoints from the
ten days before (a Google or Meta ad click, the newsletter, Instagram), the rest with none.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import ingest
from mos.commerce.customers import CustomerIn
from mos.core.db import OrgContext
from mos.core.timezones import known_zone
from mos.vault import secrets

MAX_DAYS = 180
CURRENCY = "INR"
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


def plan(
    brand_id: UUID, days: int, now: datetime, zone: ZoneInfo
) -> tuple[list[ingest.OrderIn], list[ingest.ConversionIn]]:
    """The demo orders and leads of the ``days`` days before today (in the brand's zone)."""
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
            value = 350_000 + int(u("value") * 500_000)
            returning = u("returning") < 0.25
            customer = f"demo-{int(u('who') * 40)}" if returning else f"demo-{day}-{n}"
            refunds: tuple[ingest.RefundIn, ...] = ()
            # The first order always carries one, so a demo never shows a refund-free shop
            # (with few orders, one in twenty leaves none about once in a hundred brands).
            if u("refund") < 0.05 or (back == days and n == 0):
                refunds = (
                    ingest.RefundIn(
                        f"demo-{day}-{n}-r1",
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
                    f"demo-{day}-{n}",
                    at,
                    CURRENCY,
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
) -> Seeded:
    orders, leads = plan(brand_id, min(max(days, 1), MAX_DAYS), now, known_zone(time_zone))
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
