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
