"""What Meta charges for a delivered template message (backlog 6.6.2), so that a broadcast
reserves the most it can cost before anything is sent (``mos.budget.exposure``).

Meta prices per message since 2025-07-01: only a delivered template message is charged, by
the template's category and the recipient's country calling code, in the currency the
WhatsApp Business Account is billed in (INR for Indian businesses from 2026-01-01). Rates
change only on 1 January, 1 April, 1 July and 1 October. A rate here is per 1,000 delivered
messages in the currency's minor unit, Meta's own unit for a marketing message's max price
(``bid_amount``: ₹0.87 a delivery is 87000), so money stays whole numbers.

Read 2026-12-15 (README.md): Meta's rate card is a file the pricing page links, which was
not readable here; the India rates below are as two secondary sources gave them, alike, for
the quarter from 2026-10-01 (unchanged since 2026-01-01). ``CONFIRMED_UNTIL`` is the last
day of that quarter. A day after it is priced at ``MARGIN`` times the last confirmed rate,
rounded up, since the next quarter's rate is not known yet. A currency or country without a
rate here is never sent to (None), so nothing goes out at a price nobody reserved.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Final

CONFIRMED_UNTIL: Final = date(2026, 12, 31)
# A rate past CONFIRMED_UNTIL: 3/2 of the last confirmed one.
MARGIN: Final = (3, 2)
CATEGORIES: Final = ("MARKETING", "UTILITY")
# (currency, country calling code) -> category -> minor units per 1,000 delivered messages.
CARD: Final[Mapping[tuple[str, str], Mapping[str, int]]] = {
    # India, billed in INR: marketing ₹0.8631, utility ₹0.1150 a delivered message.
    ("INR", "91"): {"MARKETING": 86_310, "UTILITY": 11_500},
}
_CODES: Final = sorted({code for _, code in CARD}, key=len, reverse=True)


def calling_code(number: str) -> str | None:
    """The country calling code of a number (digits with the country code) the card knows."""
    digits = number.lstrip("+")
    return next((code for code in _CODES if digits.startswith(code)), None)


def per_thousand(currency: str, number: str, category: str, day: date) -> int | None:
    """Minor units per 1,000 delivered messages of ``category`` to ``number`` on ``day``;
    None when the card has no rate for them."""
    code = calling_code(number)
    rates = CARD.get((currency.upper(), code)) if code is not None else None
    if rates is None or category not in rates:
        return None
    rate = rates[category]
    if day > CONFIRMED_UNTIL:
        up, down = MARGIN
        rate = -(-rate * up // down)
    return rate


def most(
    currency: str, numbers: Iterable[str], category: str, first_day: date, last_day: date
) -> int | None:
    """The most messages to ``numbers`` can cost in minor units, rounded up: every one
    delivered, each on its dearest day from ``first_day`` to ``last_day``. None when any of
    them has no rate."""
    total = 0
    for number in numbers:
        rate = dearest(currency, number, category, first_day, last_day)
        if rate is None:
            return None
        total += rate
    return -(-total // 1_000)


def dearest(
    currency: str, number: str, category: str, first_day: date, last_day: date
) -> int | None:
    """The most one delivered message of ``category`` to ``number`` can cost from
    ``first_day`` to ``last_day``, per 1,000 in minor units; None without a rate."""
    rates = [per_thousand(currency, number, category, d) for d in (first_day, last_day)]
    if None in rates:
        return None
    return max(r for r in rates if r is not None)


def charged(currency: str, number: str, category: str, day: date) -> int | None:
    """What one delivered message of ``category`` to ``number`` cost on ``day``, per 1,000
    in minor units: only a confirmed rate. None past ``CONFIRMED_UNTIL`` or without a rate,
    so a margin meant for reserving is never kept as what Meta charged."""
    if day > CONFIRMED_UNTIL:
        return None
    return per_thousand(currency, number, category, day)
