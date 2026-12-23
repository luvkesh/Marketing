"""Demo orders are worked out from the brand's id alone, so every brand must get the
mix the Money page explains: at least one refunded order, whatever its id."""

from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from mos.commerce import demo

NOW = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)


def test_every_brand_gets_a_refunded_demo_order() -> None:
    zone = ZoneInfo("Asia/Kolkata")
    for i in range(400):
        orders, _ = demo.plan(UUID(int=i), 14, NOW, zone)
        refunded = [o for o in orders if o.refunds]
        assert refunded, f"brand {i} has no refunded demo order"
        assert all(0 < r.amount_minor < o.value_minor for o in refunded for r in o.refunds)


def test_the_same_brand_gets_the_same_demo_orders() -> None:
    zone = ZoneInfo("UTC")
    assert demo.plan(UUID(int=7), 5, NOW, zone) == demo.plan(UUID(int=7), 5, NOW, zone)


def test_sample_orders_are_in_the_organization_s_currency() -> None:
    zone = ZoneInfo("Asia/Tokyo")
    inr, _ = demo.plan(UUID(int=7), 5, NOW, zone)
    for currency, low, high in (("USD", 41_00, 100_00), ("JPY", 6_100, 15_100)):
        orders, _ = demo.plan(UUID(int=7), 5, NOW, zone, currency)
        assert {o.currency for o in orders} == {currency}
        assert all(low <= o.value_minor <= high for o in orders), currency
        # Their own ids: sample orders seeded in INR before are not changed orders.
        assert all(o.external_id.startswith(f"demo-{currency.lower()}-") for o in orders)
        assert all(0 < r.amount_minor < o.value_minor for o in orders for r in o.refunds)
    assert {o.currency for o in inr} == {"INR"}
    assert inr[0].external_id.startswith("demo-2026-")
    assert demo.price(350_000, "KWD") == 12_765  # INR 3,500 is about KWD 12.765
