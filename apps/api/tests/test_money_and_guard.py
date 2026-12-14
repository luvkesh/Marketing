from decimal import Decimal

import pytest

from mos.audience.guard import SensitiveAttributeError, check_definition
from mos.catalog.service import gross_margin, parse_products_csv
from mos.core.money import to_decimal, to_minor


@pytest.mark.parametrize(
    ("amount", "currency", "minor"),
    [
        ("1299.50", "INR", 129950),
        ("1,299", "INR", 129900),
        ("100", "JPY", 100),
        ("1.234", "KWD", 1234),
        ("0", "USD", 0),
    ],
)
def test_to_minor(amount: str, currency: str, minor: int) -> None:
    assert to_minor(amount, currency) == minor


@pytest.mark.parametrize(
    ("amount", "currency"),
    [("1.005", "INR"), ("1.5", "JPY"), ("abc", "INR"), ("NaN", "INR"), ("Infinity", "USD")],
)
def test_to_minor_rejects(amount: str, currency: str) -> None:
    with pytest.raises(ValueError, match=r"not a|more decimals"):
        to_minor(amount, currency)


def test_to_decimal_roundtrip() -> None:
    assert to_decimal(129950, "INR") == Decimal("1299.50")


def test_margin() -> None:
    assert gross_margin(10000, 6000).value_pct == Decimal("40.00")
    assert gross_margin(3, 1).value_pct == Decimal("66.67")
    for price, cost, reason in [
        (None, 1, "price missing"),
        (100, None, "unit cost missing"),
        (0, 0, "price is zero"),
    ]:
        m = gross_margin(price, cost)
        assert (m.value_pct, m.status, m.reason) == (None, "unavailable", reason)


def test_csv_rejects_whole_file_on_any_error() -> None:
    text = "sku,name,price,currency\nA1,Alpha,100.50,INR\nA1,Dup,5,INR\nB2,Beta,1.999,INR\n"
    result = parse_products_csv(text, "INR")
    assert [e["line"] for e in result.errors] == [3, 4]


def test_csv_defaults_currency() -> None:
    result = parse_products_csv("sku,name,price\nA1,Alpha,10\n", "INR")
    assert result.errors == []
    assert result.rows[0]["currency"] == "INR"
    assert result.rows[0]["price_minor"] == 1000


@pytest.mark.parametrize(
    ("definition", "category"),
    [
        ({"interests": ["people with diabetes"]}, "health"),
        ({"needs": ["Hindu pilgrims"]}, "religion"),
        ({"interests": ["LGBTQ travel"]}, "sexual_orientation"),
        ({"purchase_behaviors": ["users in debt"]}, "financial_vulnerability"),
        ({"religion": "any"}, "unknown_attribute"),
    ],
)
def test_guard_blocks_sensitive(definition: dict[str, object], category: str) -> None:
    with pytest.raises(SensitiveAttributeError) as exc:
        check_definition(definition)
    assert category in {f["category"] for f in exc.value.findings}


def test_guard_allows_ordinary_segments() -> None:
    check_definition(
        {
            "geographies": ["IN-MH", "IN-KA"],
            "age_range": "25-40",
            "interests": ["weekend getaways", "international travel"],
            "price_sensitivity": "medium",
            "preferred_channels": ["instagram", "whatsapp"],
        },
        name="Young professionals in metros",
    )
