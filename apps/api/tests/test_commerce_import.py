"""Orders and conversions from a CSV file and demo orders (backlog 7.6.1): amounts read
exactly, rows refused by line, the same file twice changing nothing, refunds once each,
the signed API and a file counting an order once between them, and demo orders kept in
the demo realm only."""

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_commerce_ingest import Shop, order, shop

pytestmark = pytest.mark.integration

ORDERS = """Order_ID,ordered_at,currency,value,margin,email,refund_id,refund_amount,refunded_at,note
B-1,2026-12-05,INR,"1,250.50",200,asha@example.com,,,,first
B-2,2026-12-05T18:30:00,INR,999,,,R-1,100.25,2026-12-06,
B-2,2026-12-05T18:30:00,INR,999,,,R-2,50,2026-12-07,
B-3,2026-12-06,INR,10.555,,,,,,too many decimals
B-4,not a date,INR,10,,,,,,
B-2,2026-12-05T18:30:00,INR,998,,,R-3,1,2026-12-07,disagrees
"""
WINDOW = "?start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def upload(s: Shop, csv: str, kind: str = "orders", who: str | None = None) -> Any:
    r = await s.client.post(
        f"{s.base}/orders/import",
        json={"kind": kind, "csv": csv},
        headers=auth(who or s.owner),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_file_is_read_exactly_once_and_its_bad_rows_are_named(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    first = await upload(s, ORDERS)
    assert {k: first[k] for k in ("rows", "created", "duplicate", "updated", "refunds_added")} == {
        "rows": 6,
        "created": 2,
        "duplicate": 0,
        "updated": 0,
        "refunds_added": 2,
    }
    assert first["ignored_columns"] == ["note"]
    assert [p["line"] for p in first["invalid"]] == [5, 6, 7]
    assert "10.555" in first["invalid"][0]["reason"]
    assert "differs from its row on line 3" in first["invalid"][2]["reason"]

    again = await upload(s, ORDERS)
    assert (again["created"], again["duplicate"], again["refunds_added"]) == (0, 2, 0)

    orders = {o["external_id"]: o for o in await s.get(f"/orders{WINDOW}")}
    assert set(orders) == {"B-1", "B-2"}
    # Read in the brand's time zone (Asia/Kolkata): midnight there is 18:30 UTC the day before.
    assert orders["B-1"]["ordered_at"].startswith("2026-12-04T18:30:00")
    assert (orders["B-1"]["value_minor"], orders["B-1"]["margin_minor"]) == (125_050, 20_000)
    assert orders["B-1"]["has_customer"] is True
    assert (orders["B-2"]["value_minor"], orders["B-2"]["refunded_minor"]) == (99_900, 15_025)
    assert all(o["source"] == "csv" for o in orders.values())

    # The same order by the signed API is the same order.
    key = await s.issue()
    same = order("B-2", ordered_at="2026-12-05T13:00:00Z", value_minor=99_900)
    r = await s.send(key, "orders", {"orders": [same]})
    assert r.json()["items"][0]["outcome"] == "duplicate"

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "commerce.imported")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(e.data["created"], e.data["invalid"]) for e in events] == [(2, 3), (0, 3)]


async def test_a_file_names_unknown_currencies_negative_values_and_early_refunds(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    csv = (
        "order_id,ordered_at,currency,value,refund_id,refund_amount,refunded_at\n"
        "D-6,2026-12-10T12:00:00+05:30,XXX,500.00,,,\n"
        "D-7,2026-12-10,INR,-50,,,\n"
        "D-1,2026-12-10,INR,500,RD1,100.00,2026-12-01\n"
        "D-2,2026-12-10,JPY,1500,,,\n"
        "D-3,2026-12-10,INR,500,RD3,0,2026-12-11\n"
    )
    result = await upload(s, csv)
    assert result["created"] == 1
    assert {p["line"]: p["reason"] for p in result["invalid"]} == {
        2: "'XXX' is not a currency code (ISO 4217), for example INR or USD",
        3: "value '-50' is below zero: give the amount paid (a refund goes in refund_amount)",
        4: "refunded_at is before the order was placed",
        6: "a refund must be more than zero",
    }


async def test_conversions_from_a_file_and_who_may_import(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    csv = (
        "conversion_id,name,occurred_at,value,currency,phone\n"
        "L-1,lead,2026-12-10T10:00:00Z,,,98765 43210\n"
        "L-2,signup,2026-12-10,49.99,INR,\n"
        "L-3,lead,2026-12-11,5,,\n"
    )
    result = await upload(s, csv, "conversions", s.admin)
    assert (result["created"], [p["line"] for p in result["invalid"]]) == (2, [4])
    assert sorted(c["name"] for c in await s.get(f"/conversions{WINDOW}")) == ["lead", "signup"]
    owner_id = await user_id_of(client, s.owner)
    marketer, _ = await add_member(test_db, UUID(s.org), owner_id, "marketer")
    r = await client.post(
        f"{s.base}/orders/import", json={"kind": "orders", "csv": ORDERS}, headers=auth(marketer)
    )
    assert r.status_code == 403
    r = await client.post(
        f"{s.base}/orders/import",
        json={"kind": "orders", "csv": "id,when\n1,2\n"},
        headers=auth(s.owner),
    )
    assert (r.status_code, r.json()["code"]) == (422, "columns_required")
    other = await shop(client, test_db)
    r = await client.post(
        f"{other.base}/orders/import", json={"kind": "orders", "csv": ORDERS}, headers=auth(s.owner)
    )
    assert r.status_code in (403, 404)


async def test_demo_orders_stay_in_the_demo_realm_and_seed_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    r = await client.post(f"{s.base}/orders/demo", json={"days": 14}, headers=auth(s.owner))
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["orders_created"] >= 14 * 3
    r = await client.post(f"{s.base}/orders/demo", json={"days": 14}, headers=auth(s.owner))
    again = r.json()
    assert (again["orders_created"], again["conversions_created"]) == (0, 0)
    assert again["already_there"] == first["orders_created"] + first["conversions_created"]

    live = await s.get("/revenue")
    assert live["classification"] == "unavailable"
    demo = await s.get("/revenue?data_realm=demo")
    assert demo["data_realm"] == "demo"
    # With no window given, Sales counts the same 30 full brand days as Money's "30 days".
    money = await s.get("/commercial/compare?days=30&data_realm=demo")
    assert datetime.fromisoformat(demo["start"]).date() == date.fromisoformat(money["first_day"])
    assert datetime.fromisoformat(demo["end"]).date() == date.fromisoformat(
        money["last_day"]
    ) + timedelta(days=1)
    (inr,) = demo["by_currency"]
    assert inr["orders"] == first["orders_created"]
    assert 0 < inr["refunded_minor"] < inr["gross_minor"]
    assert inr["margin_minor"] is not None
    assert inr["customers"] < inr["orders"]  # returning customers
    orders = await s.get("/orders?data_realm=demo&limit=5")
    assert {o["source"] for o in orders} == {"demo"}
    assert await s.get("/orders") == []
    # A viewer cannot seed (data.manage).
    owner_id = await user_id_of(client, s.owner)
    sub, _ = await add_member(test_db, UUID(s.org), owner_id, "viewer")
    r = await client.post(f"{s.base}/orders/demo", json={"days": 1}, headers=auth(sub))
    assert r.status_code == 403


async def test_a_bad_amount_is_named_by_the_files_column(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    found = await upload(
        s,
        "order_id,ordered_at,currency,value,margin\n"
        "N-1,2026-12-05,INR,-5,\n"
        "N-2,2026-12-05,INR,999999999999999999,\n"
        "N-3,2026-12-05,INR,100,-20\n",
    )
    assert found["created"] == 1  # a negative margin is a loss, not a mistake
    reasons = {p["line"]: p["reason"] for p in found["invalid"]}
    assert reasons[2] == (
        "value '-5' is below zero: give the amount paid (a refund goes in refund_amount)"
    )
    assert "value_minor" not in reasons[3]
    assert reasons[3].startswith("value ")


async def test_a_row_with_more_values_than_the_header_is_skipped(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """An amount typed with a comma and no quotes shifts every value after it (w1-11)."""
    s = await shop(client, test_db)
    found = await upload(
        s,
        "order_id,ordered_at,currency,value,margin,email,phone\n"
        "RY-1004,2026-12-21 14:00,INR,999,,,\n"
        "RY-1005,2026-12-21 15:00,INR,1,250.50,,,\n",
    )
    assert found["created"] == 1
    assert [p["line"] for p in found["invalid"]] == [3]
    assert found["invalid"][0]["reason"].startswith("it has 8 values and the header has 7.")
    assert {o["external_id"] for o in await s.get(f"/orders{WINDOW}")} == {"RY-1004"}
