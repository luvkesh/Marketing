"""Prices written in copy, found in code (backlog L.3): a currency marker next to a number.

A marker is a symbol (``₹``, ``$``, ``£``, ``€``, ``د.إ``), a word people write (``Rs``,
``Rs.``, ``Dhs``) or an ISO 4217 code (``AED 220``, ``220 AED``). A dollar sign alone may be
any dollar (``US$``, ``S$``, ``A$``, ``C$`` and ``NZ$`` say which). Nothing here converts:
a market version's prices are written by a person or drafted and then checked.
"""

import re
from dataclasses import dataclass
from typing import Final

from mos.core.money import KNOWN_CURRENCIES

_DOLLARS: Final = frozenset({"USD", "SGD", "AUD", "CAD", "NZD", "HKD"})
# Longest first, so "US$" is read before "$".
SYMBOLS: Final[dict[str, frozenset[str]]] = {
    "NZ$": frozenset({"NZD"}),
    "US$": frozenset({"USD"}),
    "HK$": frozenset({"HKD"}),
    "S$": frozenset({"SGD"}),
    "A$": frozenset({"AUD"}),
    "C$": frozenset({"CAD"}),
    "$": _DOLLARS,
    "₹": frozenset({"INR"}),
    "£": frozenset({"GBP"}),
    "€": frozenset({"EUR"}),
    "¥": frozenset({"JPY", "CNY"}),
    "৳": frozenset({"BDT"}),
    "د.إ": frozenset({"AED"}),
}
WORDS: Final[dict[str, frozenset[str]]] = {
    "rs.": frozenset({"INR"}),
    "rs": frozenset({"INR"}),
    "dhs": frozenset({"AED"}),
    "dh": frozenset({"AED"}),
}
_NUMBER = r"\d+(?:,\d+)*(?:\.\d+)?"
_SYMBOL = "|".join(re.escape(s) for s in SYMBOLS)
_WORD = r"(?<![A-Za-z])(?:Rs\.?|Dhs|Dh|[A-Z]{3})(?![A-Za-z])"
_BEFORE = re.compile(rf"(?P<m>{_SYMBOL}|{_WORD})\s?(?P<n>{_NUMBER})", re.IGNORECASE)
_AFTER = re.compile(rf"(?P<n>{_NUMBER})\s?(?P<m>(?<![A-Za-z])[A-Z]{{3}}(?![A-Za-z]))")


@dataclass(frozen=True, slots=True)
class Price:
    text: str
    amount: str
    currencies: frozenset[str]
    start: int
    end: int


def _currencies(marker: str) -> frozenset[str] | None:
    if marker in SYMBOLS:
        return SYMBOLS[marker]
    if marker.casefold() in WORDS:
        return WORDS[marker.casefold()]
    code = marker.upper()
    # A code only when written in capitals ("AED 220"), so "the 220" is not a price.
    return frozenset({code}) if marker.isupper() and code in KNOWN_CURRENCIES else None


def find(text: str) -> list[Price]:
    """The prices in ``text``, in order, none overlapping."""
    found: list[Price] = []
    for pattern in (_BEFORE, _AFTER):
        for m in pattern.finditer(text):
            currencies = _currencies(m["m"])
            if currencies is None:
                continue
            if any(p.start < m.end() and m.start() < p.end for p in found):
                continue
            found.append(Price(m[0], m["n"], currencies, m.start(), m.end()))
    return sorted(found, key=lambda p: p.start)


def without_prices(text: str) -> str:
    """``text`` with its prices taken out (for the figures left to keep)."""
    out, last = [], 0
    for p in find(text):
        out.append(text[last : p.start])
        last = p.end
    out.append(text[last:])
    return " ".join(out)
