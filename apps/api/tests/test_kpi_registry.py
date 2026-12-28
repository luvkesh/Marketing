"""KPI registry and calculation engine (backlog 2.6.3, P2 exit criterion 5): every v1
formula, zero and missing inputs, currencies, and the aggregation rules."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mos.measurement.engine import InputRow, calculate
from mos.measurement.formula import FormulaError, parse
from mos.measurement.registry import LOCK_FILE, KpiDefinition, load, lock_entries, registry

REG = registry()


def kpi(key: str) -> KpiDefinition:
    definition = REG.get(key)
    assert definition is not None, key
    return definition


def row(channel: str | None = None, currency: str | None = None, **values: int | None) -> InputRow:
    return InputRow(values=dict(values), channel=channel, currency=currency)


# --- registry ---------------------------------------------------------------------------------


def test_registry_loads_every_v1_kpi() -> None:
    keys = {d.key for d in REG.latest()}
    assert len(keys) == 78
    # Lead Hunter's funnel (backlog L.4.1).
    assert {"hunted_leads", "calls_booked", "leads_won", "ready_leads"} <= keys
    # Money comparisons: sales credited per campaign.
    assert "first_party_attributed_revenue" in keys
    # P7 7.7.1: the commercial page.
    assert {"ad_spend", "first_party_roas", "contribution_after_ad_spend"} <= keys
    # P6 6.8.5: a reply in another community.
    assert {"reply_score", "reply_answers"} <= keys
    for expected in ("ctr", "cpc", "cpm", "roas", "mer", "cac", "net_sentiment", "unique_reach"):
        assert expected in keys
    # P6 6.5.6: email campaigns.
    assert {
        "email_delivery_rate",
        "email_bounce_rate",
        "email_soft_bounce_rate",
        "email_complaint_rate",
    } <= keys
    # P6 6.3.1: Core Web Vitals, field and lab, phones and desktops apart.
    assert {"field_lcp_p75_phone", "field_inp_p75_desktop", "lab_tbt_phone"} <= keys
    # P6 6.3.2: single pages from Search Console and Google Analytics.
    assert {
        "page_clicks",
        "page_impressions",
        "page_ctr",
        "page_search_position",
        "landing_sessions",
        "landing_key_events",
        "landing_key_event_rate",
    } <= keys


def test_published_versions_are_locked_and_unchanged() -> None:
    locked = json.loads(LOCK_FILE.read_text())
    assert lock_entries(REG) == locked, (
        "a KPI definition changed or was added without updating the lock; published "
        "versions are immutable (add <key>.v<N+1>.yaml) and new ones are locked with "
        "`python -m mos.cli kpi-lock`"
    )


def test_changing_a_published_definition_is_detected(tmp_path: Path) -> None:
    source = Path(LOCK_FILE).parent / "ctr.v1.yaml"
    (tmp_path / "ctr.v1.yaml").write_text(
        source.read_text().replace("clicks / impressions * 100", "clicks / impressions * 1000")
    )
    edited = lock_entries(load(tmp_path))
    assert edited["ctr@1"] != json.loads(LOCK_FILE.read_text())["ctr@1"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"formula": "clicks / views * 100"}, "formula uses"),
        ({"unit": "currency"}, "formula gives number but unit is currency"),
        ({"classification": "measured"}, "single source metric"),
        ({"aggregation": "sum"}, "applies to a single metric"),
        ({"key": "Bad-Key"}, "String should match pattern"),
        ({"extra_field": 1}, "Extra inputs are not permitted"),
    ],
)
def test_invalid_definitions_are_refused(change: dict[str, object], message: str) -> None:
    data = kpi("ctr").model_dump()
    data.update(change)
    with pytest.raises(ValueError, match=message):
        KpiDefinition.model_validate(data)


def test_file_name_must_match_key_and_version(tmp_path: Path) -> None:
    source = Path(LOCK_FILE).parent / "ctr.v1.yaml"
    (tmp_path / "ctr.v2.yaml").write_text(source.read_text())
    with pytest.raises(ValueError, match="does not match"):
        load(tmp_path)


# --- formula language -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os').system('id')",
        "clicks.real",
        "clicks ** 2",
        "clicks / impressions * 100.5",
        "clicks if impressions else 0",
        "max(clicks, impressions)",
        "clicks < impressions",
        "[clicks]",
        "clicks / ",
    ],
)
def test_formula_language_refuses_anything_but_arithmetic(text: str) -> None:
    with pytest.raises(FormulaError):
        parse(text)


@pytest.mark.parametrize(
    ("text", "inputs", "message"),
    [
        ("leads / spend", {"leads": "number", "spend": "money"}, "divide a number by money"),
        ("spend * cost", {"spend": "money", "cost": "money"}, "multiply money by money"),
        ("spend + leads", {"spend": "money", "leads": "number"}, "add or subtract money"),
        ("spend / other", {"spend": "money"}, "not a declared input"),
    ],
)
def test_formula_units_are_checked(text: str, inputs: dict[str, str], message: str) -> None:
    with pytest.raises(FormulaError, match=message):
        parse(text).dimension(inputs)  # type: ignore[arg-type]


# --- calculations -----------------------------------------------------------------------------


def test_ctr() -> None:
    result = calculate(kpi("ctr"), [row(clicks=37, impressions=1200)])
    assert (result.status, result.value, result.classification) == ("ok", "3.08", "calculated")
    assert result.inputs == {"clicks": "37", "impressions": "1200"}


def test_ratio_of_sums_not_mean_of_ratios() -> None:
    rows = [row(clicks=1, impressions=10), row(clicks=99, impressions=100)]
    # Mean of ratios would be (10% + 99%) / 2 = 54.5%.
    assert calculate(kpi("ctr"), rows).value == "90.91"


def test_zero_denominator_is_unavailable_not_zero() -> None:
    result = calculate(kpi("ctr"), [row(clicks=0, impressions=0)])
    assert (result.status, result.value, result.classification) == (
        "unavailable",
        None,
        "unavailable",
    )
    assert result.reason == "zero denominator: impressions"


def test_missing_input_is_unavailable_with_how_many_rows() -> None:
    rows = [row(clicks=5, impressions=100), row(clicks=None, impressions=50)]
    result = calculate(kpi("ctr"), rows)
    assert result.status == "unavailable"
    assert result.reason == "missing input: clicks (1 of 2 rows)"


def test_no_rows_is_unavailable() -> None:
    assert calculate(kpi("impressions"), []).reason == "no data for this scope and period"


def test_money_kpis_use_minor_units_and_currency_exponents() -> None:
    inr = calculate(kpi("cpc"), [row(currency="INR", spend=1234567, clicks=1000)])
    assert (inr.value, inr.unit, inr.currency) == ("12.35", "currency", "INR")
    jpy = calculate(kpi("cpc"), [row(currency="JPY", spend=10000, clicks=3)])
    # In the currency's own decimals: yen have none, dinars three (never rounded to two).
    assert (jpy.value, jpy.currency) == ("3333", "JPY")
    kwd = calculate(kpi("first_party_revenue"), [row(currency="KWD", first_party_revenue=1234)])
    assert kwd.value == "1.234"
    yen = calculate(kpi("first_party_revenue"), [row(currency="JPY", first_party_revenue=1500)])
    assert yen.value == "1500"
    cpm = calculate(kpi("cpm"), [row(currency="INR", spend=50000, impressions=20000)])
    assert cpm.value == "25.00"


def test_mixed_currencies_are_refused() -> None:
    rows = [row(currency="INR", spend=100, clicks=1), row(currency="USD", spend=100, clicks=1)]
    result = calculate(kpi("cpc"), rows)
    assert result.reason == "mixed currencies (INR, USD); convert with an FX snapshot first"


def test_money_must_be_integer_minor_units() -> None:
    bad = InputRow(values={"spend": Decimal("10.5"), "clicks": 1}, currency="INR")
    assert calculate(kpi("cpc"), [bad]).reason == "spend must be integer minor units"
    assert (
        calculate(kpi("cpc"), [row(spend=100, clicks=1)]).reason == "money inputs need a currency"
    )


def test_ratio_of_money_is_dimensionless() -> None:
    rows = [row(currency="INR", attributed_revenue=450000, spend=100000)]
    context = {"attribution_model": "last_touch", "attribution_window": "7d_click"}
    result = calculate(kpi("roas"), rows, context)
    assert (result.value, result.currency, result.context) == ("4.50", None, context)


def test_roas_requires_its_attribution_model_and_window() -> None:
    rows = [row(currency="INR", attributed_revenue=450000, spend=100000)]
    result = calculate(kpi("roas"), rows, {"attribution_model": "last_touch"})
    assert result.reason == "required context missing: attribution_window"


def test_reach_is_never_summed_across_periods() -> None:
    rows = [
        InputRow(
            {"unique_reach": 1000},
            channel="instagram",
            period=(date(2026, 12, 1), date(2026, 12, 1)),
        ),
        InputRow(
            {"unique_reach": 1200},
            channel="instagram",
            period=(date(2026, 12, 2), date(2026, 12, 2)),
        ),
    ]
    result = calculate(kpi("unique_reach"), rows)
    assert result.status == "unavailable"
    assert "not additive" in (result.reason or "")


def test_reach_across_platforms_is_a_labelled_proxy() -> None:
    december = (date(2026, 12, 1), date(2026, 12, 31))
    rows = [
        InputRow({"unique_reach": 1000}, channel="instagram", period=december),
        InputRow({"unique_reach": 700}, channel="facebook", period=december),
    ]
    result = calculate(kpi("unique_reach"), rows)
    assert (result.value, result.classification) == ("1700", "proxy")
    assert result.notes == ["sum of platform values (not deduplicated across platforms)"]


def test_engagement_rates_are_not_combined_across_channels() -> None:
    rows = [
        row(channel="instagram", engagements=50, reach=1000),
        row(channel="linkedin", engagements=20, reach=400),
    ]
    assert calculate(kpi("er_reach"), rows).reason == (
        "er_reach is not combined across channels; compare per channel"
    )
    assert calculate(kpi("er_reach"), rows[:1]).value == "5.00"


def test_estimated_kpis_say_so() -> None:
    result = calculate(
        kpi("net_sentiment"),
        [row(positive_mentions=60, negative_mentions=15, classified_mentions=100)],
    )
    assert (result.value, result.classification) == ("45.00", "estimated")


def test_net_scores_can_be_negative() -> None:
    result = calculate(kpi("nps"), [row(promoters=10, detractors=30, responses=80)])
    assert result.value == "-25.0"


def test_payback_days() -> None:
    rows = [
        row(
            currency="INR",
            acquisition_costs=300000,
            new_customers=10,
            daily_contribution_per_customer=1000,
        )
    ]
    assert calculate(kpi("payback_days"), rows).value == "30"


def test_weighted_averages_are_ratios_of_sums() -> None:
    # Two locations: 4.0 stars over 10 reviews and 5.0 over 90 reviews.
    rows = [row(rating_points=40, review_count=10), row(rating_points=450, review_count=90)]
    assert calculate(kpi("review_rating"), rows).value == "4.90"


def test_rounding_is_half_even() -> None:
    assert calculate(kpi("ctr"), [row(clicks=1, impressions=8)]).value == "12.50"
    assert calculate(kpi("ctr"), [row(clicks=1, impressions=1600)]).value == "0.06"


@pytest.mark.parametrize("definition", REG.latest(), ids=lambda d: d.key)
def test_every_kpi_computes_from_sample_inputs(definition: KpiDefinition) -> None:
    values: dict[str, int | None] = {name: 3 for name in definition.inputs}
    if definition.key == "marketing_roi":
        values["incremental_contribution"] = 9
    context = {c: "test" for c in definition.requires_context}
    result = calculate(definition, [InputRow(values, currency="INR")], context)
    assert result.status == "ok", result.reason
    assert result.value is not None
    assert result.classification == definition.classification


@given(st.lists(st.tuples(st.integers(0, 10**9), st.integers(1, 10**9)), min_size=1, max_size=20))
def test_ratio_of_sums_property(pairs: list[tuple[int, int]]) -> None:
    rows = [row(clicks=c, impressions=i) for c, i in pairs]
    expected = Decimal(sum(c for c, _ in pairs)) / Decimal(sum(i for _, i in pairs)) * 100
    result = calculate(kpi("ctr"), rows)
    assert result.value == str(expected.quantize(Decimal("0.01")))


@given(st.lists(st.one_of(st.none(), st.integers(0, 10**6)), min_size=1, max_size=10))
def test_missing_is_never_zero(values: list[int | None]) -> None:
    result = calculate(kpi("impressions"), [row(impressions=v) for v in values])
    if None in values:
        assert result.status == "unavailable"
        assert result.value is None
    else:
        assert result.value == str(sum(v for v in values if v is not None))
