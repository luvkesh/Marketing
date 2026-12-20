"""Money as integer minor units with an ISO 4217 currency (ADR-010). Never floats."""

import re
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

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
