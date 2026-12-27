"""Inputs the 2026-12-20 bug sweep found turning into server errors or wrong values: they
are refused (or read) where they come in, before a column or a date can break."""

from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from mos.api.bi_schemas import (
    MAX_PRICE_MINOR,
    AudienceIn,
    ClaimPatch,
    CompetitorIn,
    CompetitorOut,
    MarketIn,
    ProductIn,
    ProductPatch,
)
from mos.api.objective_routes import ObjectiveIn, TargetIn
from mos.api.schemas import BrandCreate, OrganizationCreate, OrganizationUpdate
from mos.api.season_routes import SeasonEventIn
from mos.catalog.service import parse_products_csv
from mos.core.money import to_minor


def test_an_unknown_or_overlong_time_zone_is_refused_when_a_brand_is_made() -> None:
    for zone in ("Mars/Phobos", "x" * 65, ""):
        with pytest.raises(ValidationError):
            BrandCreate(name="Main", timezone=zone)
        with pytest.raises(ValidationError):
            OrganizationCreate(name="Co", brand_name="Main", timezone=zone)
    assert BrandCreate(name="Main", timezone="Europe/London").timezone == "Europe/London"


def test_a_language_code_longer_than_its_column_is_refused() -> None:
    with pytest.raises(ValidationError):
        BrandCreate(name="Main", default_language="en-" + "x" * 20)
    assert BrandCreate(name="Main", default_language="hi-IN").default_language == "hi-IN"


def test_names_of_only_spaces_are_refused_and_others_are_trimmed() -> None:
    with pytest.raises(ValidationError):
        BrandCreate(name="   ")
    with pytest.raises(ValidationError):
        OrganizationCreate(name=" ", brand_name="Main")
    assert OrganizationCreate(name="  Acme  ", brand_name="Main").name == "Acme"


def test_an_organization_cannot_lose_its_name_or_currency() -> None:
    with pytest.raises(ValidationError):
        OrganizationUpdate.model_validate({"name": None})
    with pytest.raises(ValidationError):
        OrganizationUpdate.model_validate({"default_currency": None})
    # Leaving them out keeps them; the legal name may be cleared.
    assert OrganizationUpdate.model_validate({"legal_name": None}).model_fields_set == {
        "legal_name"
    }


def test_product_fields_longer_than_their_columns_and_huge_prices_are_refused() -> None:
    base = {"sku": "A1", "name": "Tea", "currency": "INR"}
    for extra in (
        {"category": "c" * 201},
        {"inventory_source": "s" * 101},
        {"price_minor": MAX_PRICE_MINOR + 1},
        {"unit_cost_minor": 10**19},
    ):
        with pytest.raises(ValidationError):
            ProductIn.model_validate({**base, **extra})
    with pytest.raises(ValidationError):
        ProductPatch(category="c" * 201)
    with pytest.raises(ValidationError):
        MarketIn(country="IN", currency="INR", region="r" * 101)


def test_editing_a_statement_checks_its_markets_like_a_new_one() -> None:
    with pytest.raises(ValidationError):
        ClaimPatch(markets=["IN", "X"])
    assert ClaimPatch(markets=["IN"]).markets == ["IN"]


def test_a_goal_target_too_large_for_its_column_is_refused() -> None:
    with pytest.raises(ValidationError):
        TargetIn(kpi_key="sessions", target_value=Decimal("1e30"))
    with pytest.raises(ValidationError):
        TargetIn(kpi_key="sessions", target_value=Decimal("1.0000001"))
    assert TargetIn(kpi_key="sessions", target_value=Decimal("12500.5")).target_value == Decimal(
        "12500.5"
    )


def test_commas_are_read_only_as_digit_grouping() -> None:
    assert to_minor("1,299.50", "INR") == 129_950
    assert to_minor("1,00,000", "INR") == 10_000_000
    assert to_minor("1,234,567", "USD") == 123_456_700
    for typo in ("1,2,3", "1,0", "12,34", ",100"):
        with pytest.raises(ValueError, match="not a number"):
            to_minor(typo, "INR")


def test_a_product_file_names_the_line_with_a_long_value_or_a_bad_price() -> None:
    text = (
        "sku,name,category,price\n"
        f"A1,Tea,{'c' * 201},10\n"
        "A2,Coffee,,-5\n"
        f"A3,Milk,,{'9' * 25}\n"
        "A4,Water,,12\n"
    )
    result = parse_products_csv(text, "INR")
    assert [(e["line"], e["error"]) for e in result.errors] == [
        (2, "the category is longer than 200 characters"),
        (3, "the price cannot be below zero"),
        (4, "the price is too large"),
    ]
    assert [r["sku"] for r in result.rows] == ["A4"]


def test_a_product_file_without_its_columns_names_them_in_words() -> None:
    result = parse_products_csv("price\n10\n", "INR")
    assert result.errors == [
        {
            "line": 1,
            "error": "the file has no name or sku column; "
            "the first line names the columns, separated by commas",
        }
    ]


def test_a_product_file_explains_its_errors_in_plain_words() -> None:
    text = (
        "sku,name,price,availability,currency\n"
        "A1,Tea,abc,,INR\n"
        "A2,Coffee,10,Sold out,INR\n"
        "A3,Milk,10,,ZZZ\n"
        "A3,Milk again,10,,INR\n"
        "A4,Water,12,In Stock,INR\n"
    )
    result = parse_products_csv(text, "INR")
    errors = [(e["line"], e["error"]) for e in result.errors]
    assert errors == [
        (2, "the price abc is not an amount like 1299.50 in INR"),
        (
            3,
            "the availability is one of: In stock, Limited, Out of stock, Pre-order, "
            "Discontinued, Not applicable",
        ),
        (4, "ZZZ is not a currency code, for example INR or USD"),
        (5, "the product code A3 is in the file twice"),
    ]
    # The page's own words for an availability are read as its value.
    assert [(r["sku"], r["availability"]) for r in result.rows] == [("A4", "in_stock")]


def test_a_made_up_currency_code_is_refused_where_money_comes_in() -> None:
    from mos.core.money import KNOWN_CURRENCIES, known_currency

    assert {"INR", "USD", "EUR", "JPY", "AED"} <= KNOWN_CURRENCIES
    assert known_currency("INR") == "INR"
    for code in ("XYZ", "ABC", "QQQ"):
        with pytest.raises(ValueError, match="not a currency code"):
            known_currency(code)
    with pytest.raises(ValidationError):
        MarketIn(country="IN", currency="XYZ", languages=["hi-IN"])
    assert MarketIn(country="IN", currency="INR", languages=["hi-IN"]).currency == "INR"


def test_a_brand_time_zone_the_zone_database_does_not_know_is_a_422() -> None:
    from mos.core.errors import ProblemError
    from mos.core.timezones import known_zone

    assert known_zone("Asia/Kolkata").key == "Asia/Kolkata"
    for zone in ("Mars/Phobos", "", "../etc"):
        with pytest.raises(ProblemError) as caught:
            known_zone(zone)
        assert (caught.value.status, caught.value.code) == (422, "invalid_timezone")


def test_names_with_nothing_that_shows_are_refused_and_others_are_trimmed() -> None:
    """Bug t6-9: "   " and a zero-width space made empty-looking competitors."""
    for blank in ("   ", "\u200b", " \u200b\u2060 ", "\ufeff", "\u3000"):
        with pytest.raises(ValidationError):
            CompetitorIn(name=blank)
        with pytest.raises(ValidationError):
            AudienceIn(name=blank)
        with pytest.raises(ValidationError):
            BrandCreate(name=blank)
    assert CompetitorIn(name="\u200b Rival Air ").name == "Rival Air"
    # A name inside may keep its joiners (emoji, scripts that need them).
    assert CompetitorIn(name="Chai\u200dCo").name == "Chai\u200dCo"
    goal = {
        "category": "sales",
        "priority": 1,
        "timeframe_start": "2027-01-01",
        "timeframe_end": "2027-02-01",
    }
    with pytest.raises(ValidationError):
        ObjectiveIn.model_validate({**goal, "name": "\u200b"})
    # What was stored before the check is still shown.
    assert CompetitorOut.model_validate({"id": uuid4(), "name": "   "}).name == "   "


def test_an_organization_takes_only_real_currency_and_country_codes() -> None:
    """Bug t6-10: "ZZZ" and "ZZ" were accepted (budgets then refused the currency)."""
    for bad in ({"default_currency": "ZZZ"}, {"country": "ZZ"}, {"country": "XX"}):
        with pytest.raises(ValidationError):
            OrganizationUpdate.model_validate(bad)
        with pytest.raises(ValidationError):
            OrganizationCreate.model_validate({"name": "Co", "brand_name": "Main", **bad})
    ok = OrganizationUpdate.model_validate({"default_currency": "USD", "country": "GB"})
    assert (ok.default_currency, ok.country) == ("USD", "GB")


def test_free_text_of_competitors_and_audiences_has_a_limit() -> None:
    """Bug t6-11: unbounded strings in the request schemas."""
    with pytest.raises(ValidationError):
        CompetitorIn(name="Rival", notes="x" * 5001)
    with pytest.raises(ValidationError):
        AudienceIn(name="Group", description="x" * 5001)


def test_a_festival_day_far_from_today_is_refused_on_its_own_field() -> None:
    """Bug t6-12: 9999-12-31 got a message naming no field."""
    base = {"name": "Diwali", "kind": "festival", "starts_on": "2027-11-08"}
    for field in ("starts_on", "ends_on"):
        with pytest.raises(ValidationError) as refused:
            SeasonEventIn.model_validate({**base, field: "9999-12-31"})
        (error,) = refused.value.errors()
        assert error["loc"] == (field,)
        assert "within 10 years of today" in error["msg"]
    assert SeasonEventIn.model_validate(base).starts_on.year == 2027
