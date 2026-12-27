from datetime import date
from decimal import Decimal

import pytest

from mos.audience.guard import SensitiveAttributeError, check_definition
from mos.budget import periods
from mos.budget.ledger import refused_text
from mos.budget.models import Budget
from mos.catalog.service import gross_margin, parse_products_csv
from mos.core.money import format_minor, to_decimal, to_minor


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


@pytest.mark.parametrize(
    ("name", "definition"),
    [
        ("Pune families", {"geographies": ["Shivajinagar, Pune"]}),
        ("Jewellery lovers", {"geographies": ["Jaipur"]}),
        ("Hindustan Times readers", {"interests": ["Hindustani music"]}),
        ("Weather forecaster fans", {"geographies": ["Chhatrapati Shivaji Terminus"]}),
        ("Sikkim and Jaisalmer trips", {"geographies": ["Sikkim", "Jaisalmer", "Shivpuri"]}),
        ("Festive shoppers", {"interests": ["Christmas markets", "Jewel box hotels"]}),
    ],
)
def test_guard_allows_indian_places_and_products(name: str, definition: dict[str, object]) -> None:
    check_definition(definition, name=name)


@pytest.mark.parametrize(
    "text", ["HIV support", "Jewish families", "Hindus abroad", "Muslims", "caste groups"]
)
def test_guard_still_blocks_whole_words(text: str) -> None:
    with pytest.raises(SensitiveAttributeError):
        check_definition({"interests": [text]})


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Grandparents with health conditions", "health"),
        ("People with chronic diseases", "health"),
        ("Recovering from illnesses", "health"),
        ("Survivors of cancers", "health"),
        ("Taking medications", "health"),
        ("Diagnoses we can help", "health"),
        ("Upper castes", "religion"),
        ("Lesbians who travel", "sexual_orientation"),
        ("Bisexuals abroad", "sexual_orientation"),
        ("Swing voters", "political_opinion"),
        ("Trade unions members", "union_membership"),
        ("People with criminal records", "criminal_record"),
        ("Criminal histories checked", "criminal_record"),
        ("People with debts", "financial_vulnerability"),
        ("After loan defaults", "financial_vulnerability"),
    ],
)
def test_guard_blocks_plurals_of_every_term(text: str, category: str) -> None:
    with pytest.raises(SensitiveAttributeError) as exc:
        check_definition({}, name=text)
    assert category in {f["category"] for f in exc.value.findings}


@pytest.mark.parametrize(
    ("minor", "currency", "text"),
    [
        (5_000_000, "INR", "₹50,000.00"),
        (11_164_083, "INR", "₹1,11,640.83"),
        (0, "INR", "₹0.00"),
        (5, "INR", "₹0.05"),
        (10_000_000, "USD", "$100,000.00"),
        (1234, "KWD", "KWD 1.234"),
        (150_000, "JPY", "¥150,000"),
        (-250, "EUR", "-€2.50"),
    ],
)
def test_format_minor(minor: int, currency: str, text: str) -> None:
    assert format_minor(minor, currency) == text


def test_a_budget_refusal_reads_in_plain_words() -> None:
    b = Budget(name="Paid media", limit_minor=5_000_000, currency="INR")
    window = periods.Window(date(2026, 11, 22), date(2027, 2, 21))
    assert refused_text(b, window, 6_000_000, 2_750_000, more=False) == (
        "the hard budget “Paid media” is already ₹10,000.00 over its limit of ₹50,000.00 "
        "for 22 Nov 2026 to 20 Feb 2027; this could spend ₹27,500.00"
    )
    # Used to the limit exactly: nothing left, not over.
    assert refused_text(b, window, 5_000_000, 1, more=False) == (
        "the hard budget “Paid media” has ₹0.00 of ₹50,000.00 left for "
        "22 Nov 2026 to 20 Feb 2027; this could spend ₹0.01"
    )
    one_day = periods.Window(date(2026, 12, 23), date(2026, 12, 24))
    assert refused_text(b, one_day, 4_000_000, 2_000_000, more=True) == (
        "the hard budget “Paid media” has ₹10,000.00 of ₹50,000.00 left for "
        "23 Dec 2026; this could spend ₹20,000.00 more"
    )
