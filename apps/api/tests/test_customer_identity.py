"""One person is one customer however each order names her (t5-1, t2-1): by email on one
order and by phone on another, or by the shop's own id and her email."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_commerce_ingest import Shop, order, shop

pytestmark = pytest.mark.integration

WINDOW = "?start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def add_contact(s: Shop, **body: Any) -> str:
    r = await s.client.post(f"{s.base}/contacts", json=body, headers=auth(s.owner))
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def refs(s: Shop, key: dict[str, Any], *items: dict[str, Any]) -> None:
    r = await s.send(key, "orders", {"orders": list(items)})
    assert r.status_code == 200, r.text
    assert {i["outcome"] for i in r.json()["items"]} <= {"created", "duplicate"}, r.text


async def test_an_order_by_email_and_one_by_phone_are_one_customer_through_her_contact(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    kiran = await add_contact(s, email="kiran.live@example.in", phone="+91 99000 11223")
    await refs(
        s,
        key,
        order("KIRAN-1", value_minor=200_000, customer={"email": "Kiran.Live@example.in"}),
        order("KIRAN-2", value_minor=300_000, customer={"phone": "9900011223"}),
    )
    revenue = await s.get(f"/revenue{WINDOW}")
    assert revenue["by_currency"][0]["orders"] == 2
    assert revenue["by_currency"][0]["customers"] == 1
    timeline = await s.get(f"/contacts/{kiran}/timeline")
    assert [(t["orders"], t["gross_minor"]) for t in timeline["orders"]] == [(2, 500_000)]
    # Sent again unchanged: still a duplicate, not a change of customer.
    await refs(s, key, order("KIRAN-2", value_minor=300_000, customer={"phone": "9900011223"}))


async def test_an_order_with_the_shops_id_and_her_email_recovers_her_booking_and_reaches_her(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    asha = await add_contact(s, email="asha@example.in")
    checkout = {
        "external_id": "CK-1001",
        "started_at": "2026-12-09T09:30:00+05:30",
        "currency": "INR",
        "value_minor": 1_249_900,
        "customer": {"email": "Asha@Example.in"},
    }
    r = await s.send(key, "checkouts", {"checkouts": [checkout]})
    assert r.status_code == 200, r.text
    await refs(s, key, order("B-5001", customer={"id": "CUST-77", "email": "asha@example.in"}))
    listed = await s.get("/checkouts")
    assert [(c["external_id"], c["status"]) for c in listed] == [("CK-1001", "recovered")]
    timeline = await s.get(f"/contacts/{asha}/timeline")
    assert [t["orders"] for t in timeline["orders"]] == [1]
    # Known limit (one reference per order, no migration): a later order by the id alone
    # cannot be tied to her, since no stored order carries both.
    await refs(s, key, order("B-5002", customer={"id": "CUST-77"}))
    revenue = await s.get(f"/revenue{WINDOW}")
    assert revenue["by_currency"][0]["customers"] == 2  # B-5002's id ref was never linked


async def test_earlier_references_stay_and_later_orders_join_them(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    # No contact: an id-only order keeps the id's reference, as before.
    await refs(s, key, order("R-1", customer={"id": "CUST-9"}))
    # The same id with an email joins R-1 instead of starting a new customer.
    await refs(s, key, order("R-2", customer={"id": "CUST-9", "email": "ravi@example.in"}))
    revenue = await s.get(f"/revenue{WINDOW}")
    assert revenue["by_currency"][0]["customers"] == 1
    # An unreadable email beside an id is ignored, as it always was.
    await refs(s, key, order("R-4", customer={"id": "CUST-9", "email": "not an address"}))
    revenue = await s.get(f"/revenue{WINDOW}")
    assert revenue["by_currency"][0]["customers"] == 1
    # One reference per order: with no contact to join them, the email alone cannot be
    # tied to the id (R-2 kept the id's reference). Adding her contact does not rewrite it.
    await refs(s, key, order("R-3", customer={"email": "Ravi@example.in"}))
    revenue = await s.get(f"/revenue{WINDOW}")
    assert revenue["by_currency"][0]["customers"] == 2
