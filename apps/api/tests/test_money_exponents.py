"""ISO 4217 exponents for every currency on offer (D01) and amounts that read two ways (D02)."""

import pytest

from mos.core.money import exponent, format_minor, to_minor

ZERO = ("BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND")
ZERO_MORE = ("VUV", "XAF", "XOF", "XPF")
THREE = ("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND")


@pytest.mark.parametrize("code", ZERO + ZERO_MORE)
def test_currencies_without_decimals(code: str) -> None:
    assert exponent(code) == 0
    assert to_minor("1500", code) == 1500
    with pytest.raises(ValueError, match="more decimals"):
        to_minor("1.5", code)


@pytest.mark.parametrize("code", THREE)
def test_currencies_with_three_decimals(code: str) -> None:
    assert exponent(code) == 3
    assert to_minor("1.234", code) == 1234
    assert format_minor(1234, code) == f"{code} 1.234"


@pytest.mark.parametrize(
    ("amount", "currency"), [("1.000", "EUR"), ("2.500", "INR"), ("1.000", "JPY")]
)
def test_a_point_and_three_digits_is_refused_with_a_hint(amount: str, currency: str) -> None:
    with pytest.raises(ValueError, match=r"use a point for cents, for example 1234\.56"):
        to_minor(amount, currency)


@pytest.mark.parametrize(
    ("amount", "currency", "minor"),
    [
        ("1.000", "KWD", 1000),
        ("0.500", "EUR", 50),
        ("1000", "EUR", 100000),
        ("1,000", "EUR", 100000),
        ("1,000.50", "EUR", 100050),
        ("1.0000", "EUR", 100),
        ("1234.56", "EUR", 123456),
    ],
)
def test_clear_amounts_still_parse(amount: str, currency: str, minor: int) -> None:
    assert to_minor(amount, currency) == minor


def test_a_decimal_comma_is_refused_with_the_hint() -> None:
    with pytest.raises(ValueError, match=r"not a number.*use a point for cents"):
        to_minor("1234,56", "EUR")
