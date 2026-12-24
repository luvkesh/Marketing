"""A phone number without its country code takes the organization's country's code (D04),
and national numbers follow that country's own lengths (D03)."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.contacts import addresses
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_commerce_ingest import order, shop


@pytest.mark.parametrize(
    ("typed", "code", "e164"),
    [
        ("050 123 4567", "971", "+971501234567"),
        ("50 123 4567", "971", "+971501234567"),
        ("971501234567", "971", "+971501234567"),
        ("9876 5432", "965", "+96598765432"),
        ("96598765432", "965", "+96598765432"),
        ("0151 23456789", "49", "+4915123456789"),
        ("030 123456", "49", "+4930123456"),
        ("06 1234 5678", "39", "+390612345678"),
        ("312 345 6789", "39", "+393123456789"),
        ("07700 900123", "44", "+447700900123"),
        ("98450 12345", "91", "+919845012345"),
        ("2125550123", "1", "+12125550123"),
    ],
)
def test_national_numbers_of_each_country(typed: str, code: str, e164: str) -> None:
    assert addresses.phone(typed, code) == e164


@pytest.mark.parametrize(
    ("typed", "code", "reason"),
    [
        ("12345", "971", "too short"),
        ("0012", "49", "digits"),
        ("00 0151 2345", "49", "0"),
        ("9845012345678", "91", "has 13 digits"),
        ("98450", "91", "too short"),
        ("12345678901234", "44", "too many"),
    ],
)
def test_numbers_that_cannot_be_right_are_refused(typed: str, code: str, reason: str) -> None:
    with pytest.raises(addresses.AddressError, match=reason):
        addresses.phone(typed, code)


def test_without_a_known_country_a_number_needs_its_code() -> None:
    assert addresses.calling_code("AE") == "971"
    assert addresses.calling_code("zz") is None
    assert addresses.phone("+971 50 123 4567", None) == "+971501234567"
    with pytest.raises(addresses.AddressError, match="country code"):
        addresses.phone("050 123 4567", None)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_a_us_shops_order_and_contact_use_plus_one(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    r = await client.patch(
        f"/api/v1/orgs/{s.org}", json={"country": "US"}, headers=auth(s.owner)
    )
    assert r.status_code == 200, r.text
    key = await s.issue()
    body = {
        "orders": [
            order("U-1", currency="USD", customer={"phone": "2125550123"}),
            order("U-2", currency="USD", customer={"phone": "+1 212 555 0123"}),
        ]
    }
    r = await s.send(key, "orders", body)
    assert [i["outcome"] for i in r.json()["items"]] == ["created", "created"], r.text
    async with test_db.owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT external_id, customer_ref FROM customer_order "
                    "WHERE organization_id = :o ORDER BY external_id"
                ),
                {"o": s.org},
            )
        ).all()
    refs = {str(k): v for k, v in rows}
    assert refs["U-1"] is not None and refs["U-1"] == refs["U-2"]

    r = await client.post(
        f"{s.base}/contacts", json={"phone": "212 555 0123"}, headers=auth(s.owner)
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone"] == "+12125550123"
    r = await client.post(
        f"{s.base}/contacts",
        json={"phone": "98450 12345", "default_calling_code": "91"},
        headers=auth(s.owner),
    )
    assert r.status_code == 201, r.text
    assert r.json()["phone"] == "+919845012345"
