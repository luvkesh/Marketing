"""Prices written in copy, found in code (backlog L.3): a currency marker next to a number.

A marker is a symbol (``₹``, ``$``, ``£``, ``€``, ``د.إ``), a word people write (``Rs``,
``Rs.``, ``Dhs``, ``rupees``, ``ரூ``, ``रु``, ``درهم``, the Indian ``499/-``) or an ISO 4217
code (``AED 220``, ``220 AED``), before or after the number. A dollar sign alone may be any
dollar (``US$``, ``S$``, ``A$``, ``C$`` and ``NZ$`` say which); a rupee word is the market's
currency when that is a rupee (INR, NPR, PKR, LKR), INR otherwise. A code counts only in
capitals and next to a number, and not when it is also a common English word (``ALL 3
days``, ``TOP 10``, ``TRY 2 hours``). Numbers may be in any script's digits (``₹४९९``,
``٢٢٠ درهم``) and grouped the Western, Indian or European way. Nothing here converts: a
market version's prices are written by a person or drafted and then checked.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from mos.core.money import KNOWN_CURRENCIES, exponent

_DOLLARS: Final = frozenset({"USD", "SGD", "AUD", "CAD", "NZD", "HKD"})
# The currencies called rupees, written "Rs", "रु" or "499/-" where they are used.
RUPEES: Final = frozenset({"INR", "NPR", "PKR", "LKR"})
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
    "₨": RUPEES,
    "£": frozenset({"GBP"}),
    "€": frozenset({"EUR"}),
    "¥": frozenset({"JPY", "CNY"}),
    "৳": frozenset({"BDT"}),
    "د.إ": frozenset({"AED"}),
    "د.ك": frozenset({"KWD"}),
    "ر.س": frozenset({"SAR"}),
    "ر.ق": frozenset({"QAR"}),
}
# Words, matched case-blind and whole (not inside a longer word).
WORDS: Final[dict[str, frozenset[str]]] = {
    "rupees": RUPEES,
    "rupee": RUPEES,
    "rupiya": RUPEES,
    "rs.": RUPEES,
    "rs": RUPEES,
    "रुपये": RUPEES,
    "रुपए": RUPEES,
    "रुपया": RUPEES,
    "रु.": RUPEES,
    "रु": RUPEES,
    "रू.": RUPEES,
    "रू": RUPEES,
    "ரூபாய்": RUPEES,
    "ரூ.": RUPEES,
    "ரூ": RUPEES,
    "روپے": RUPEES,
    "روپیہ": RUPEES,
    "درهم": frozenset({"AED"}),
    "دراهم": frozenset({"AED"}),
    "dhs": frozenset({"AED"}),
    "dh": frozenset({"AED"}),
}
# ISO 4217 codes that are also common English words: in capitals ad copy ("ALL 3 DAYS",
# "TOP 10", "100 CUP", "TRY 2 hours") they are words, not prices.
NOT_CODES: Final = frozenset(
    {"ALL", "AMD", "BAM", "BOB", "CUP", "GEL", "MAD", "MOP", "NAD", "PEN", "RON", "SOS"}
    | {"TOP", "TRY"}
)
# The Indian "499/-": a whole rupee amount.
_DASH: Final = "/-"
# Digits of any script; a comma, dot or the Arabic separators between groups.
_NUMBER = r"\d+(?:[,.\u066b\u066c]\d+)*"
_MARKERS = sorted([*SYMBOLS, *WORDS], key=len, reverse=True)
_MARKER = "|".join(re.escape(s) for s in _MARKERS)
_CODE = r"[A-Z]{3}"
_BEFORE = re.compile(rf"(?P<m>{_MARKER}|{_CODE})\s?(?P<n>{_NUMBER})", re.IGNORECASE)
_AFTER = re.compile(
    rf"(?P<n>{_NUMBER})\s?(?P<m>{re.escape(_DASH)}|{_MARKER}|{_CODE})", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class Price:
    text: str
    # The number as written, its digits in ASCII ("४९९" is "499").
    amount: str
    currencies: frozenset[str]
    start: int
    end: int


def ascii_digits(text: str) -> str:
    """``text`` with every decimal digit of any script as its ASCII digit (``२`` is ``2``,
    ``٢`` is ``2``) and the Arabic thousands and decimal separators as ``,`` and ``.``."""
    out = []
    for c in text:
        if c == "\u066c":
            out.append(",")
        elif c == "\u066b":
            out.append(".")
        elif not c.isascii() and unicodedata.decimal(c, None) is not None:
            out.append(str(unicodedata.decimal(c)))
        else:
            out.append(c)
    return "".join(out)


def _wordlike(c: str) -> bool:
    return unicodedata.category(c)[0] in "LMN"


def _currencies(marker: str, rupee: frozenset[str]) -> frozenset[str] | None:
    found = SYMBOLS.get(marker) or WORDS.get(marker.casefold())
    if marker == _DASH or found is RUPEES:
        return rupee
    if found is not None:
        return found
    code = marker.upper()
    # A code only when written in capitals ("AED 220"), so "the 220" is not a price.
    if marker.isupper() and code in KNOWN_CURRENCIES and code not in NOT_CODES:
        return frozenset({code})
    return None


def _whole(text: str, start: int, end: int, marker: str) -> bool:
    """A marker made of letters stands alone: "रु" in "गुरु 5" or "Rs" in "Hrs 5" is not one."""
    if not _wordlike(marker[0]) and not _wordlike(marker[-1]):
        return True
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    return not (_wordlike(marker[0]) and _wordlike(before)) and not (
        _wordlike(marker[-1]) and _wordlike(after)
    )


def find(text: str, currency: str | None = None) -> list[Price]:
    """The prices in ``text``, in order, none overlapping. ``currency``: the market's, so a
    rupee word ("Rs 799", "रू 799") in a Nepal market is NPR (INR when it is no rupee)."""
    rupee = frozenset({currency if currency in RUPEES else "INR"})
    found: list[Price] = []
    for pattern in (_BEFORE, _AFTER):
        for m in pattern.finditer(text):
            currencies = _currencies(m["m"], rupee)
            if currencies is None or not _whole(text, m.start("m"), m.end("m"), m["m"]):
                continue
            if m.start("n") > 0 and text[m.start("n") - 1].isdigit():
                continue
            if any(p.start < m.end() and m.start() < p.end for p in found):
                continue
            found.append(Price(m[0], ascii_digits(m["n"]), currencies, m.start(), m.end()))
    return sorted(found, key=lambda p: p.start)


def currency_of(price: Price, prefer: str | None = None) -> str:
    """The one currency a price is in: ``prefer`` (the market's, say) when the marker allows
    it, else the marker's usual one (a dollar sign USD, a rupee word INR, a yen sign JPY)."""
    if prefer is not None and prefer in price.currencies:
        return prefer
    for usual in ("USD", "INR", "JPY"):
        if usual in price.currencies:
            return usual
    return min(price.currencies)


_EUROPEAN = re.compile(r"^\d{1,3}(?:\.\d{3})+(?:,\d+)?$|^\d+,\d{1,2}$")
_GROUPED = re.compile(r"^\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d+)?$|^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")


def amount_minor(amount: str, currency: str) -> int | None:
    """``amount`` as written (``1,299.50``, ``1,50,000``, ``1.234,56``, ``12.345``) in the
    currency's minor units, or None when it cannot be read as one (more decimals than the
    currency has, or a grouping that is no grouping). Never a float."""
    text = ascii_digits(amount)
    digits = exponent(currency)
    if _GROUPED.match(text):
        text = text.replace(",", "")
    elif digits != 3 and _EUROPEAN.match(text):
        # "1.234,56" or "12,50": dots group, the comma is the decimal point. A KWD "12.345"
        # is twelve dinars and 345 fils, read below.
        text = text.replace(".", "").replace(",", ".")
    elif digits == 0 and re.match(r"^\d{1,3}(?:\.\d{3})+$", text):
        text = text.replace(".", "")
    if not re.match(r"^\d+(?:\.\d+)?$", text):
        return None
    scaled = Decimal(text).scaleb(digits)
    if scaled != scaled.to_integral_value():
        return None
    return int(scaled)


def without_prices(text: str, currency: str | None = None) -> str:
    """``text`` with its prices taken out (for the figures left to keep)."""
    out, last = [], 0
    for p in find(text, currency):
        out.append(text[last : p.start])
        last = p.end
    out.append(text[last:])
    return " ".join(out)
