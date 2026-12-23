"""Money as integer minor units with an ISO 4217 currency (ADR-010). Never floats."""

import re
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Annotated

from pydantic import AfterValidator, Field

# ISO 4217 minor-unit exponents that differ from 2. Extend as markets are added.
_EXPONENTS = {
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
    "CLP": 0,
    "ISK": 0,
    "BHD": 3,
    "KWD": 3,
    "OMR": 3,
    "JOD": 3,
}


# ISO 4217 currencies in use (2026), so a typo ("ZZZ", "XYZ") is refused where it is
# typed instead of making a budget or rule that no amount can ever match.
KNOWN_CURRENCIES: frozenset[str] = frozenset(
    {
        "AED",
        "AFN",
        "ALL",
        "AMD",
        "ANG",
        "AOA",
        "ARS",
        "AUD",
        "AWG",
        "AZN",
        "BAM",
        "BBD",
        "BDT",
        "BGN",
        "BHD",
        "BIF",
        "BMD",
        "BND",
        "BOB",
        "BRL",
        "BSD",
        "BTN",
        "BWP",
        "BYN",
        "BZD",
        "CAD",
        "CDF",
        "CHF",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CVE",
        "CZK",
        "DJF",
        "DKK",
        "DOP",
        "DZD",
        "EGP",
        "ERN",
        "ETB",
        "EUR",
        "FJD",
        "FKP",
        "GBP",
        "GEL",
        "GHS",
        "GIP",
        "GMD",
        "GNF",
        "GTQ",
        "GYD",
        "HKD",
        "HNL",
        "HTG",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "IQD",
        "IRR",
        "ISK",
        "JMD",
        "JOD",
        "JPY",
        "KES",
        "KGS",
        "KHR",
        "KMF",
        "KPW",
        "KRW",
        "KWD",
        "KYD",
        "KZT",
        "LAK",
        "LBP",
        "LKR",
        "LRD",
        "LSL",
        "LYD",
        "MAD",
        "MDL",
        "MGA",
        "MKD",
        "MMK",
        "MNT",
        "MOP",
        "MRU",
        "MUR",
        "MVR",
        "MWK",
        "MXN",
        "MYR",
        "MZN",
        "NAD",
        "NGN",
        "NIO",
        "NOK",
        "NPR",
        "NZD",
        "OMR",
        "PAB",
        "PEN",
        "PGK",
        "PHP",
        "PKR",
        "PLN",
        "PYG",
        "QAR",
        "RON",
        "RSD",
        "RUB",
        "RWF",
        "SAR",
        "SBD",
        "SCR",
        "SDG",
        "SEK",
        "SGD",
        "SHP",
        "SLE",
        "SOS",
        "SRD",
        "SSP",
        "STN",
        "SVC",
        "SYP",
        "SZL",
        "THB",
        "TJS",
        "TMT",
        "TND",
        "TOP",
        "TRY",
        "TTD",
        "TWD",
        "TZS",
        "UAH",
        "UGX",
        "USD",
        "UYU",
        "UZS",
        "VES",
        "VND",
        "VUV",
        "WST",
        "XAF",
        "XCD",
        "XOF",
        "XPF",
        "YER",
        "ZAR",
        "ZMW",
        "ZWG",
    }
)


def known_currency(code: str) -> str:
    """For a Pydantic ``AfterValidator``: the code if it is a real ISO 4217 currency."""
    if code not in KNOWN_CURRENCIES:
        raise ValueError(f"{code!r} is not a currency code (ISO 4217), for example INR or USD")
    return code


# A request field holding a currency: three capitals, and a real one.
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$"), AfterValidator(known_currency)]


def exponent(currency: str) -> int:
    return _EXPONENTS.get(currency.upper(), 2)


_GROUPED = re.compile(
    r"^[+-]?\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d*)?$|^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d*)?$"
)


def to_minor(amount: str | Decimal, currency: str) -> int:
    """Parse a decimal amount ("1299.50") into minor units. Rejects excess precision."""
    text = str(amount).strip()
    if "," in text:
        # Commas only as digit grouping, Indian (1,00,000) or Western (100,000): "1,0"
        # or "1,2,3" is a typo, not ten or a hundred and twenty-three.
        if not _GROUPED.match(text):
            raise ValueError(f"not a number: {amount!r}")
        text = text.replace(",", "")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {amount!r}") from exc
    if not value.is_finite():
        raise ValueError(f"not a finite number: {amount!r}")
    scaled = value.scaleb(exponent(currency))
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount!r} has more decimals than {currency} allows")
    return int(scaled.to_integral_value(rounding=ROUND_HALF_EVEN))


def to_decimal(minor: int, currency: str) -> Decimal:
    return Decimal(minor).scaleb(-exponent(currency))


# The signs people read for the currencies the product serves; any other shows its code.
_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}
# Currencies whose countries count in lakhs and crores (1,00,000), as the web's money.ts.
_LAKH_GROUPING = frozenset({"INR", "NPR", "BDT", "PKR"})


def _grouped(whole: str, lakh: bool) -> str:
    if len(whole) <= 3:
        return whole
    head, tail = whole[:-3], whole[-3:]
    size = 2 if lakh else 3
    parts: list[str] = []
    while head:
        parts.insert(0, head[-size:])
        head = head[:-size]
    return ",".join([*parts, tail])


def format_minor(minor: int, currency: str) -> str:
    """129950 INR -> "₹1,299.50", 10000000 USD -> "$100,000.00": an amount as people read
    it in a message, grouped the currency's way (mirrors the web's ``formatMinor``)."""
    code = currency.upper()
    digits = exponent(code)
    raw = str(abs(minor)).rjust(digits + 1, "0")
    whole, fraction = (raw[:-digits], raw[-digits:]) if digits else (raw, "")
    text = _grouped(whole, code in _LAKH_GROUPING) + (f".{fraction}" if fraction else "")
    sign = "-" if minor < 0 else ""
    symbol = _SYMBOLS.get(code)
    return f"{sign}{symbol}{text}" if symbol else f"{sign}{code} {text}"
