"""First-party orders and conversions by the signed server-to-server API (backlog 7.6.1):
keys issued by owners and shown once, signatures checked (key, freshness, brand), each
item counted once by its external id, refunds added to their order, customers kept only
as a keyed hash, and nothing reachable from another organization."""

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.commerce import signing
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Shop:
    def __init__(self, client: AsyncClient, org: str, brand: str, owner: str, admin: str) -> None:
        self.client, self.org, self.brand, self.owner, self.admin = client, org, brand, owner, admin
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"
        self.ingest = f"/api/v1/ingest/orgs/{org}/brands/{brand}"

    async def issue(self) -> dict[str, Any]:
        r = await self.client.post(
            f"{self.base}/ingestion-keys", headers=auth(self.owner, mfa=True)
        )
        assert r.status_code == 201, r.text
        out: dict[str, Any] = r.json()
        return out

    async def send(
        self,
        key: dict[str, Any],
        what: str,
        body: dict[str, Any],
        *,
        at: int | None = None,
        path: str | None = None,
        secret: str | None = None,
    ) -> Response:
        raw = json.dumps(body).encode()
        stamp = str(at if at is not None else int(time.time()))
        target = path or f"{self.ingest}/{what}"
        signature = signing.sign(secret or key["secret"], stamp, "POST", target, raw)
        return await self.client.post(
            target,
            content=raw,
            headers={
                "Content-Type": "application/json",
                signing.KEY_ID_HEADER: key["key"]["id"],
                signing.TIMESTAMP_HEADER: stamp,
                signing.SIGNATURE_HEADER: signature,
            },
        )

    async def get(self, path: str, who: str | None = None) -> Any:
        r = await self.client.get(f"{self.base}{path}", headers=auth(who or self.owner))
        assert r.status_code == 200, r.text
        return r.json()


async def shop(client: AsyncClient, test_db: DbHandles) -> Shop:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    owner_id = await user_id_of(client, owner)
    admin, _ = await add_member(test_db, UUID(org["id"]), owner_id, "admin")
    return Shop(client, org["id"], brand, owner, admin)


def order(external_id: str = "A-1001", **fields: Any) -> dict[str, Any]:
    return {
        "external_id": external_id,
        "ordered_at": "2026-12-10T09:30:00+05:30",
        "currency": "INR",
        "value_minor": 1_250_000,
        **fields,
    }


async def test_only_an_owner_with_a_second_factor_issues_a_key_and_sees_it_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    r = await client.post(f"{s.base}/ingestion-keys", headers=auth(s.owner))
    assert r.status_code == 401, r.text  # no recent second factor: the step-up challenge
    r = await client.post(f"{s.base}/ingestion-keys", headers=auth(s.admin, mfa=True))
    assert r.status_code == 403, r.text
    issued = await s.issue()
    assert issued["secret"].startswith("mos_ik_")
    assert issued["key"]["version"] == 1
    assert issued["replaced"] is None
    listed = await s.get("/ingestion-keys", s.admin)
    assert [k["id"] for k in listed] == [issued["key"]["id"]]
    assert issued["secret"] not in json.dumps(listed)
    async with test_db.owner_engine.connect() as conn:
        stored = (
            await conn.execute(
                text("SELECT ciphertext, wrapped_key FROM vault_secret WHERE id = :i"),
                {"i": issued["key"]["id"]},
            )
        ).one()
    assert issued["secret"].encode() not in bytes(stored[0]) + bytes(stored[1])


async def test_the_same_order_and_conversion_sent_twice_count_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    body = {"orders": [order(margin_minor=300_000), order("A-1002", value_minor=99_900)]}
    first = await s.send(key, "orders", body)
    assert first.status_code == 200, first.text
    assert first.json()["created"] == 2
    again = await s.send(key, "orders", body)
    assert again.status_code == 200, again.text
    assert (again.json()["created"], again.json()["duplicate"]) == (0, 2)
    assert [i["id"] for i in again.json()["items"]] == [i["id"] for i in first.json()["items"]]

    window = "?start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"
    orders = await s.get(f"/orders{window}")
    assert sorted(o["external_id"] for o in orders) == ["A-1001", "A-1002"]
    revenue = await s.get(f"/revenue{window}")
    assert revenue["classification"] == "measured"
    assert revenue["by_currency"] == [
        {
            "currency": "INR",
            "orders": 2,
            "gross_minor": 1_349_900,
            "refunded_minor": 0,
            "net_minor": 1_349_900,
            "margin_minor": None,  # one order has no margin: unknown, never zero
            "orders_with_margin": 1,
            "customers": 0,
        }
    ]
    empty = await s.get("/revenue?start=2025-01-01T00:00:00Z&end=2025-02-01T00:00:00Z")
    assert empty["classification"] == "unavailable"
    assert empty["by_currency"] == []

    lead = {
        "external_id": "L-1",
        "name": "Lead",
        "occurred_at": "2026-12-11T10:00:00Z",
        "customer": {"email": "Asha@Example.com"},
    }
    for _ in range(2):
        r = await s.send(key, "conversions", {"conversions": [lead]})
        assert r.status_code == 200, r.text
    assert r.json()["duplicate"] == 1
    conversions = await s.get(f"/conversions{window}")
    assert [(c["name"], c["has_customer"]) for c in conversions] == [("lead", True)]

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("commerce.%"))
                .order_by(AuditEvent.seq)
            )
        )
    # Only requests that wrote something are audited, as the key that signed them.
    assert [(e.action, e.actor_type, e.data["created"]) for e in events] == [
        ("commerce.orders_received", "api_key", 2),
        ("commerce.conversions_received", "api_key", 1),
    ]
    assert {str(e.actor_id) for e in events} == {key["key"]["id"]}


async def test_refunds_update_their_order_once_and_never_past_its_value(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    assert (await s.send(key, "orders", {"orders": [order()]})).json()["created"] == 1
    refund = {"external_id": "R-1", "amount_minor": 250_000, "refunded_at": "2026-12-12T08:00:00Z"}
    r = await s.send(key, "orders", {"orders": [order(refunds=[refund])]})
    assert r.json()["items"][0] | {"id": None} == {
        "external_id": "A-1001",
        "outcome": "updated",
        "id": None,
        "code": None,
        "detail": None,
        "refunds_added": 1,
    }
    r = await s.send(key, "orders", {"orders": [order(refunds=[refund])]})
    assert r.json()["items"][0]["outcome"] == "duplicate"
    too_much = {**refund, "external_id": "R-2", "amount_minor": 1_000_001}
    changed = {**refund, "amount_minor": 1}
    r = await s.send(
        key,
        "orders",
        {
            "orders": [
                order(refunds=[refund, too_much]),
                order(refunds=[changed]),
                order(value_minor=1),  # the same id with another value
                order("A-2000", currency="inr", value_minor=5_00),
            ]
        },
    )
    items = r.json()["items"]
    assert [(i["outcome"], i["code"]) for i in items] == [
        ("rejected", "refund_exceeds_value"),
        ("rejected", "refund_conflict"),
        ("rejected", "external_id_conflict"),
        ("created", None),  # one item's refusal never affects another's
    ]
    orders = await s.get("/orders?start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z")
    first = next(o for o in orders if o["external_id"] == "A-1001")
    assert (first["value_minor"], first["refunded_minor"], first["net_minor"]) == (
        1_250_000,
        250_000,
        1_000_000,
    )
    assert next(o for o in orders if o["external_id"] == "A-2000")["currency"] == "INR"


async def test_unknown_currencies_and_refunds_before_their_order_are_refused(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    early = {"external_id": "R-1", "amount_minor": 100, "refunded_at": "2026-12-01T10:00:00Z"}
    r = await s.send(
        key,
        "orders",
        {
            "orders": [
                order("X-1", currency="XXX"),
                order("X-2", refunds=[early]),
                order("X-5", currency="KWD", value_minor=1_234),
            ]
        },
    )
    assert [(i["outcome"], i["code"], i["detail"]) for i in r.json()["items"]] == [
        (
            "rejected",
            "invalid_currency",
            "'XXX' is not a currency code (ISO 4217), for example INR or USD",
        ),
        ("rejected", "invalid_time", "refunded_at is before the order was placed"),
        ("created", None, None),
    ]


async def test_customers_are_kept_only_as_a_keyed_hash(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    body = {
        "orders": [
            order("C-1", customer={"email": " Asha.Rao@Example.COM "}),
            order("C-2", customer={"email": "asha.rao@example.com"}),
            order("C-3", customer={"phone": "98765 43210"}),
            order("C-4", customer={"email": "not an address"}),
        ]
    }
    r = await s.send(key, "orders", body)
    assert [i["outcome"] for i in r.json()["items"]] == [
        "created",
        "created",
        "created",
        "rejected",
    ]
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
        dump = (
            await conn.execute(
                text(
                    "SELECT row_to_json(o)::text FROM customer_order o WHERE organization_id = :o"
                ),
                {"o": s.org},
            )
        ).scalars()
        keys = (
            await conn.execute(
                text("SELECT purpose, brand_id FROM vault_secret WHERE organization_id = :o"),
                {"o": s.org},
            )
        ).all()
    refs: dict[str, str | None] = {str(k): v for k, v in rows}
    assert refs["C-1"] == refs["C-2"]
    assert len(refs["C-1"] or "") == 64
    assert refs["C-3"] not in (None, refs["C-1"])
    stored = " ".join(dump).lower()
    assert "asha" not in stored
    assert "9876543210" not in stored
    assert sorted(str(p) for p, _ in keys) == ["customer_ref_key", "ingestion_key"]
    revenue = await s.get("/revenue?start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z")
    assert revenue["by_currency"][0]["customers"] == 2


async def test_a_bad_stale_or_foreign_signature_is_refused_and_writes_nothing(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    other = await shop(client, test_db)
    key = await s.issue()
    theirs = await other.issue()
    body = {"orders": [order("X-1")]}
    old = int((datetime.now(UTC) - timedelta(minutes=6)).timestamp())
    future = int((datetime.now(UTC) + timedelta(minutes=6)).timestamp())
    attempts = [
        await s.send(key, "orders", body, at=old),
        await s.send(key, "orders", body, at=future),
        await s.send(key, "orders", body, secret=key["secret"] + "x"),
        # Signed for another path (the conversions route) and sent to orders.
        await client.post(
            f"{s.ingest}/orders",
            content=json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                signing.KEY_ID_HEADER: key["key"]["id"],
                signing.TIMESTAMP_HEADER: str(int(time.time())),
                signing.SIGNATURE_HEADER: signing.sign(
                    key["secret"],
                    str(int(time.time())),
                    "POST",
                    f"{s.ingest}/conversions",
                    json.dumps(body).encode(),
                ),
            },
        ),
        # Another organization's key, signed correctly for this organization's path.
        await other.send(theirs, "orders", body, path=f"{s.ingest}/orders"),
        # This organization's key for the other organization's path.
        await s.send(key, "orders", body, path=f"{other.ingest}/orders"),
        await client.post(f"{s.ingest}/orders", json=body),
    ]
    assert [(a.status_code, a.json()["code"]) for a in attempts] == [
        (401, "signature_invalid")
    ] * len(attempts)
    for x in (s, other):
        assert await x.get("/orders?start=2026-01-01T00:00:00Z&end=2026-12-31T00:00:00Z") == []
    # Members of one organization never read the other's orders.
    r = await client.get(f"{other.base}/orders", headers=auth(s.owner))
    assert r.status_code in (403, 404), r.text


async def test_a_rotated_key_works_for_its_grace_period_until_revoked(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    old = await s.issue()
    new = await s.issue()
    assert new["key"]["version"] == 2
    assert new["replaced"]["id"] == old["key"]["id"]
    assert new["replaced"]["usable"] is True
    assert new["replaced"]["usable_until"] is not None
    assert (await s.send(old, "orders", {"orders": [order("G-1")]})).status_code == 200
    assert (await s.send(new, "orders", {"orders": [order("G-2")]})).status_code == 200
    r = await client.post(
        f"{s.base}/ingestion-keys/{old['key']['id']}/revoke", headers=auth(s.owner, mfa=True)
    )
    assert r.status_code == 200, r.text
    assert r.json()["usable"] is False
    assert (await s.send(old, "orders", {"orders": [order("G-3")]})).status_code == 401
    assert (await s.send(new, "orders", {"orders": [order("G-4")]})).status_code == 200
    r = await client.post(
        f"{s.base}/ingestion-keys/{old['key']['id']}/revoke", headers=auth(s.admin, mfa=True)
    )
    assert r.status_code == 403
    listed = await s.get("/ingestion-keys")
    assert [(k["version"], k["status"], k["usable"]) for k in listed] == [
        (2, "active", True),
        (1, "retired", False),
    ]


async def test_orders_page_through_every_one_with_their_count(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Sales lists orders a page at a time: offset reaches the older ones and the count says
    how many there are (no more stopping at the latest 500)."""
    s = await shop(client, test_db)
    key = await s.issue()
    body = {
        "orders": [
            order(f"P-{i}", ordered_at=f"2026-12-{10 + i:02d}T10:00:00Z", value_minor=1_000 + i)
            for i in range(5)
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 5
    window = "start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"
    first = await s.get(f"/orders?{window}&limit=2")
    second = await s.get(f"/orders?{window}&limit=2&offset=2")
    last = await s.get(f"/orders?{window}&limit=2&offset=4")
    assert [[o["external_id"] for o in p] for p in (first, second, last)] == [
        ["P-4", "P-3"],
        ["P-2", "P-1"],
        ["P-0"],
    ]
    assert await s.get(f"/orders/count?{window}") == {"count": 5}
    assert await s.get(f"/orders/count?{window}&data_realm=demo") == {"count": 0}
