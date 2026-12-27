"""The % change is worked out from the values before rounding, not from the two shown values
(tester-d #2, tester-e #1): 1.75% against 1.25% shown can be +39.6%, not +40%."""

from mos.measurement import comparison
from mos.measurement.engine import InputRow, calculate
from mos.measurement.registry import registry
from mos.measurement.values import MetricValue


def kpi_value(key: str, currency: str | None = None, **inputs: int) -> MetricValue:
    kpi = registry().get(key)
    assert kpi is not None
    return calculate(kpi, [InputRow(inputs, currency=currency)])


def test_a_rate_changes_by_its_unrounded_values() -> None:
    now = kpi_value("ctr", clicks=1_734, impressions=99_039)
    before = kpi_value("ctr", clicks=1_459, impressions=116_295)
    assert (now.value, before.value) == ("1.75", "1.25")
    assert comparison.change(now, before, "higher_is_better").value.value == "39.6"


def test_money_and_ratios_change_by_their_unrounded_values() -> None:
    # Money's ROAS (tester-e #1): 2.9963 against 5.3845 is -44.4%, not the -44.2% of the
    # shown 3.00 and 5.38.
    roas = registry().get("first_party_roas")
    assert roas is not None
    context = {"attribution_model": "linear", "attribution_window": "30d"}

    def ratio(revenue: int, spend: int) -> MetricValue:
        assert roas is not None
        row = InputRow(
            {"first_party_attributed_revenue": revenue, "ad_spend": spend}, currency="INR"
        )
        return calculate(roas, [row], context)

    now, before = ratio(3_936_012, 1_313_603), ratio(6_979_723, 1_296_260)
    assert (now.value, before.value) == ("3.00", "5.38")
    assert comparison.change(now, before, "higher_is_better").value.value == "-44.4"
    # Money in a currency's minor units: 214.2857 a click against 333.3333 is -35.7%.
    cpc_now = kpi_value("cpc", "INR", spend=150_000, clicks=7)
    cpc_before = kpi_value("cpc", "INR", spend=100_000, clicks=3)
    assert (cpc_now.value, cpc_before.value) == ("214.29", "333.33")
    assert comparison.change(cpc_now, cpc_before, "lower_is_better").value.value == "-35.7"
    # Small rates: 0.0151% against 0.0149% (shown 0.02% and 0.01%) is +1.3%, not +100%.
    low_now = kpi_value("ctr", clicks=151, impressions=1_000_000)
    low_before = kpi_value("ctr", clicks=149, impressions=1_000_000)
    assert (low_now.value, low_before.value) == ("0.02", "0.01")
    assert comparison.change(low_now, low_before, "higher_is_better").value.value == "1.3"


def test_a_value_without_its_inputs_is_compared_as_shown() -> None:
    def shown(value: str) -> MetricValue:
        return MetricValue(
            kpi="ctr",
            version=1,
            status="ok",
            value=value,
            unit="percent",
            classification="calculated",
        )

    assert comparison.change(shown("1.75"), shown("1.25"), "higher_is_better").value.value == "40.0"
    # Inputs that do not give the shown value back are not trusted.
    odd = shown("1.75")
    odd.inputs = {"clicks": "1", "impressions": "1000"}
    assert comparison.change(odd, shown("1.25"), "higher_is_better").value.value == "40.0"
