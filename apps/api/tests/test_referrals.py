"""Referral programmes, codes and referred orders (backlog H.2.1, H.2.2)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.commerce.models import CustomerOrder
from mos.core.db import OrgContext, tenant_session
from mos.customers import referrals
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_commerce_ingest import Shop, order, shop


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


NOW = datetime.now(UTC)


def ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def terms(**fields: Any) -> dict[str, Any]:
    return {
        "name": "Invite a friend",
        "starts_on": (NOW - timedelta(days=60)).date().isoformat(),
        "currency": "INR",
        "inviter_reward": {"kind": "fixed", "value": 50_000},
        "friend_reward": {"kind": "percent", "value": 1_000, "cap_minor": 30_000},
        "min_order_minor": 100_000,
        "first_order_only": True,
        "hold_days": 30,
        **fields,
    }


def test_rewards_are_whole_minor_units_and_capped() -> None:
    assert referrals.reward("fixed", 50_000, None, 10) == 50_000
    assert referrals.reward("percent", 1_000, None, 99_999) == 9_999
    assert referrals.reward("percent", 1_000, 5_000, 1_000_000) == 5_000
    codes = {referrals.new_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(len(c) == 8 and not set(c) & set("01IOL") for c in codes)


async def programme(client: AsyncClient, s: Shop, **fields: Any) -> dict[str, Any]:
    r = await client.post(
        f"{s.base}/referral-programmes", json=terms(**fields), headers=auth(s.owner)
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_a_programme_changes_only_as_a_draft_and_moves_forward(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    p = await programme(client, s)
    assert (p["status"], p["version"]) == ("draft", 1)
    url = f"{s.base}/referral-programmes/{p['id']}"
    r = await client.put(url, json=terms(hold_days=7), headers=auth(s.owner))
    assert (r.status_code, r.json()["version"], r.json()["hold_days"]) == (200, 2, 7)
    r = await client.post(f"{s.base}/referral-programmes", json=terms(), headers=auth(s.owner))
    assert (r.status_code, r.json()["code"]) == (409, "name_taken")
    bad = terms(friend_reward={"kind": "percent", "value": 10_001})
    r = await client.post(f"{s.base}/referral-programmes", json=bad, headers=auth(s.owner))
    assert r.status_code == 422, r.text
    for status, code in (("ended", 409), ("active", 200), ("active", 409), ("ended", 200)):
        r = await client.post(f"{url}/status", json={"status": status}, headers=auth(s.owner))
        assert r.status_code == code, r.text
    r = await client.put(url, json=terms(), headers=auth(s.owner))
    assert (r.status_code, r.json()["code"]) == (409, "programme_not_draft")
    r = await client.post(f"{url}/codes", json={"email": "a@example.test"}, headers=auth(s.owner))
    assert (r.status_code, r.json()["code"]) == (409, "programme_ended")


async def test_referred_orders_earn_rewards_once_and_refunds_cancel_them(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    p = await programme(client, s)
    url = f"{s.base}/referral-programmes/{p['id']}"
    r = await client.post(
        f"{url}/codes", json={"email": "Inviter@Example.test"}, headers=auth(s.owner)
    )
    assert r.status_code == 201, r.text
    code = r.json()["code"]["code"]
    again = await client.post(
        f"{url}/codes", json={"email": "inviter@example.test"}, headers=auth(s.owner)
    )
    assert (again.status_code, again.json()["code"]["code"]) == (200, code)
    assert "example" not in again.text
    assert (
        await client.post(f"{url}/status", json={"status": "active"}, headers=auth(s.owner))
    ).status_code == 200

    def guest(n: str) -> dict[str, str]:
        return {"email": f"{n}@example.test"}

    key = await s.issue()
    batch = [
        order("SELF", ordered_at=ago(3), customer=guest("inviter"), referral_code=code),
        order("FRIEND-A", ordered_at=ago(2), customer=guest("a"), referral_code=code.lower()),
        order(
            "FRIEND-B",
            ordered_at=ago(2),
            customer=guest("b"),
            value_minor=50_000,
            referral_code=code,
        ),
        order("C-EARLIER", ordered_at=ago(20), customer=guest("c")),
        order("FRIEND-C", ordered_at=ago(2), customer=guest("c"), referral_code=code),
        order("FRIEND-D", ordered_at=ago(40), customer=guest("d"), referral_code=code),
        order("FRIEND-D-2", ordered_at=ago(1), customer=guest("e"), referral_code="NOPE-123"),
        order("NO-CUSTOMER", ordered_at=ago(1), referral_code=code),
    ]
    r = await s.send(key, "orders", {"orders": batch})
    assert r.status_code == 200, r.text

    listed = await s.get(f"/referrals?programme_id={p['id']}")
    by_order = {x["order_id"]: x for x in listed}
    orders = {
        o["external_id"]: o["id"]
        for o in await s.get(f"/orders?start={ago(90)}&end={NOW.isoformat()}".replace("+", "%2B"))
    }
    seen: dict[str, Any] = {ext: by_order.get(orders[ext]) for ext in orders}
    assert seen["SELF"]["reason"] == "self_referral"
    assert seen["FRIEND-B"]["reason"] == "below_minimum"
    assert seen["FRIEND-C"]["reason"] == "not_first_order"
    assert seen["NO-CUSTOMER"]["reason"] == "no_customer"
    assert seen["C-EARLIER"] is None
    a, d = seen["FRIEND-A"], seen["FRIEND-D"]
    assert (a["status"], a["inviter_reward_minor"], a["friend_reward_minor"]) == (
        "pending",
        50_000,
        30_000,
    )
    assert (d["status"], d["settled_at"] is not None) == ("confirmed", True)
    unknown = await s.get("/referrals?status=refused")
    assert {x["reason"] for x in unknown} >= {"unknown_code"}

    # The same orders again: nothing new. A full refund of A cancels its pending reward.
    refund = {"external_id": "R-A", "amount_minor": 1_250_000, "refunded_at": ago(1)}
    r = await s.send(
        key,
        "orders",
        {
            "orders": [
                *batch,
                order(
                    "FRIEND-A",
                    ordered_at=ago(2),
                    customer=guest("a"),
                    referral_code=code,
                    refunds=[refund],
                ),
            ]
        },
    )
    assert r.status_code == 200, r.text
    after = {x["order_id"]: x for x in await s.get(f"/referrals?programme_id={p['id']}")}
    assert len(after) == len(by_order)
    a = after[orders["FRIEND-A"]]
    assert (a["status"], a["reason"], a["inviter_reward_minor"]) == ("cancelled", "refunded", 0)
    assert after[orders["FRIEND-D"]]["status"] == "confirmed"

    results = await s.get(f"/referral-programmes/{p['id']}/results")
    assert results["referred_orders"]["value"] == "1"
    assert results["revenue"]["value"] == "1250000"
    assert results["reward_cost"]["value"] == "80000"
    assert results["cost_per_referred_order"]["value"] == "80000"
    assert results["statuses"]["cancelled"] == 1

    r = await client.post(f"{s.base}/referrals/match", headers=auth(s.owner))
    assert r.json() == {"matched": 0, "refused": 0, "confirmed": 0, "cancelled": 0}

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("referral%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "referral_programme.created",
        "referral_code.issued",
        "referral_programme.activated",
        "referrals.matched",
        "referrals.matched",
    ]


async def test_no_referrals_is_unavailable_and_codes_need_contacts_permission(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    p = await programme(client, s)
    results = await s.get(f"/referral-programmes/{p['id']}/results")
    assert results["referred_orders"]["value"] == "0"
    assert results["cost_per_referred_order"]["status"] == "unavailable"
    r = await client.post(
        f"{s.base}/referral-programmes/{p['id']}/codes",
        json={"email": "x@example.test"},
        headers=auth(s.admin),
    )
    assert r.status_code == 201, r.text  # admins keep contacts
    r = await client.post(
        f"{s.base}/referral-programmes/{p['id']}/codes", json={}, headers=auth(s.owner)
    )
    assert (r.status_code, r.json()["code"]) == (422, "customer_required")


async def test_an_ended_programme_and_sample_orders_make_no_referrals(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    p = await programme(client, s, hold_days=0)
    url = f"{s.base}/referral-programmes/{p['id']}"
    r = await client.post(f"{url}/codes", json={"email": "inv@example.test"}, headers=auth(s.owner))
    code = r.json()["code"]["code"]
    r = await client.post(f"{url}/status", json={"status": "active"}, headers=auth(s.owner))
    assert r.status_code == 200, r.text
    key = await s.issue()
    friend_b = order(
        "B", ordered_at=ago(2), customer={"email": "b@example.test"}, referral_code=code
    )
    assert (await s.send(key, "orders", {"orders": [friend_b]})).status_code == 200

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        session.add(
            CustomerOrder(
                organization_id=ctx.org_id,
                brand_id=UUID(s.brand),
                source="demo",
                external_id="SAMPLE-1",
                dedup_key="d" * 64,
                content_hash="c" * 64,
                ordered_at=NOW - timedelta(days=1),
                currency="INR",
                value_minor=300_000,
                customer_ref="sample-customer",
                referral_code=code,
                data_realm="demo",
            )
        )
        await session.flush()
        assert (await referrals.match(session, ctx, UUID(s.brand))).matched == 0

    r = await client.post(f"{url}/status", json={"status": "ended"}, headers=auth(s.owner))
    assert r.status_code == 200, r.text
    friend_c = order(
        "C", ordered_at=NOW.isoformat(), customer={"email": "c@example.test"}, referral_code=code
    )
    assert (await s.send(key, "orders", {"orders": [friend_c]})).status_code == 200
    listed = await s.get(f"/referrals?programme_id={p['id']}")
    assert sorted((x["status"], x["reason"]) for x in listed) == [
        ("confirmed", None),
        ("refused", "outside_programme"),
    ]
