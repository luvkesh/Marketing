"""Loyalty points (backlog H.2.3)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import OrgContext, tenant_session
from mos.customers import loyalty
from mos.customers.models import LoyaltyEntry
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_commerce_ingest import order, shop


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


NOW = datetime.now(UTC)


def ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def terms(**fields: Any) -> dict[str, Any]:
    return {
        "name": "Points",
        "starts_on": (NOW - timedelta(days=500)).date().isoformat(),
        "currency": "INR",
        "unit_minor": 10_000,
        "points_per_unit": 1,
        "tiers": [{"name": "Silver", "min_points": 0}, {"name": "Gold", "min_points": 100}],
        "expiry_days": 365,
        **fields,
    }


def test_points_and_tiers_are_whole_and_from_the_bottom() -> None:
    assert loyalty.earned(1, 10_000, 99_999) == 9
    assert loyalty.earned(3, 10_000, -5) == 0
    tiers = [{"name": "Silver", "min_points": 0}, {"name": "Gold", "min_points": 100}]
    assert (loyalty.tier_of(tiers, 99), loyalty.tier_of(tiers, 100)) == ("Silver", "Gold")
    assert loyalty.tier_of([], 5) is None
    with pytest.raises(ValueError, match="first tier"):
        loyalty.TermsIn.model_validate(terms(tiers=[{"name": "Gold", "min_points": 5}]))
    with pytest.raises(ValueError, match="more points"):
        loyalty.TermsIn.model_validate(
            terms(tiers=[{"name": "A", "min_points": 0}, {"name": "B", "min_points": 0}])
        )


async def test_orders_earn_once_refunds_take_back_and_lapsed_points_expire(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    url = f"{s.base}/loyalty-programme"
    r = await client.put(url, json=terms(), headers=auth(s.owner))
    assert (r.status_code, r.json()["status"]) == (201, "draft")
    r = await client.put(url, json=terms(), headers=auth(s.owner))
    assert (r.status_code, r.json()["version"]) == (200, 2)

    def guest(n: str) -> dict[str, str]:
        return {"email": f"{n}@example.test"}

    key = await s.issue()
    batch = [
        order("A-1", ordered_at=ago(5), customer=guest("a")),
        order("B-1", ordered_at=ago(5), customer=guest("b"), value_minor=99_900),
        order("USD-1", ordered_at=ago(5), customer=guest("a"), currency="USD"),
        order("C-OLD", ordered_at=ago(400), customer=guest("c")),
        order("NO-ONE", ordered_at=ago(5)),
    ]
    assert (await s.send(key, "orders", {"orders": batch})).status_code == 200
    assert await s.get("/loyalty-programme/balances") == []  # a draft earns nothing

    r = await client.post(f"{url}/status", json={"status": "active"}, headers=auth(s.owner))
    assert r.status_code == 200, r.text
    balances = {b["points"]: b["tier"] for b in await s.get("/loyalty-programme/balances")}
    assert balances == {125: "Gold", 9: "Silver"}  # c's 125 points lapsed after 365 days

    refund = {"external_id": "R-1", "amount_minor": 625_000, "refunded_at": ago(1)}
    again = [*batch[1:], order("A-1", ordered_at=ago(5), customer=guest("a"), refunds=[refund])]
    assert (await s.send(key, "orders", {"orders": again})).status_code == 200
    assert (await s.send(key, "orders", {"orders": again})).status_code == 200
    balances = {b["points"]: b["tier"] for b in await s.get("/loyalty-programme/balances")}
    assert balances == {62: "Silver", 9: "Silver"}

    adjust = f"{url}/adjustments"
    redeem = {"customer": guest("b"), "points": -10, "note": "redeemed at the counter"}
    r = await client.post(adjust, json=redeem, headers=auth(s.owner))
    assert (r.status_code, r.json()["code"]) == (409, "not_enough_points")
    r = await client.post(adjust, json={**redeem, "points": -9}, headers=auth(s.owner))
    assert (r.status_code, r.json()["points"]) == (201, 0)

    summary = await s.get("/loyalty-programme/summary")
    assert summary["members"]["value"] == "1"
    assert summary["points_outstanding"]["value"] == "62"
    assert summary["by_tier"] == {"Silver": 1, "Gold": 0}

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        kinds = [
            (e.kind, e.points)
            for e in await session.scalars(
                select(LoyaltyEntry).order_by(LoyaltyEntry.created_at, LoyaltyEntry.points)
            )
        ]
    assert sorted(kinds) == sorted(
        [
            ("earn", 125),
            ("earn", 9),
            ("earn", 125),
            ("expire", -125),
            ("reverse", -63),
            ("adjust", -9),
        ]
    )


async def test_without_a_programme_there_is_nothing_to_read(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    r = await client.get(f"{s.base}/loyalty-programme", headers=auth(s.owner))
    assert r.status_code == 404
    r = await client.put(f"{s.base}/loyalty-programme", json=terms(), headers=auth(s.admin))
    assert r.status_code == 201, r.text


async def _active(client: AsyncClient, s: Any) -> str:
    url = f"{s.base}/loyalty-programme"
    assert (await client.put(url, json=terms(), headers=auth(s.owner))).status_code == 201
    r = await client.post(f"{url}/status", json={"status": "active"}, headers=auth(s.owner))
    assert r.status_code == 200, r.text
    return url


async def test_sample_orders_never_earn_live_points(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    await _active(client, s)
    r = await client.post(f"{s.base}/orders/demo", json={"days": 30}, headers=auth(s.owner))
    assert r.status_code in (200, 201), r.text
    key = await s.issue()
    live = [order("L-1", ordered_at=ago(2), customer={"email": "live@example.test"})]
    assert (await s.send(key, "orders", {"orders": live})).status_code == 200
    summary = await s.get("/loyalty-programme/summary")
    assert (summary["members"]["value"], summary["points_outstanding"]["value"]) == ("1", "125")
    assert [b["points"] for b in await s.get("/loyalty-programme/balances")] == [125]


async def test_a_refund_sent_with_its_order_is_taken_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    await _active(client, s)
    key = await s.issue()
    refund = {"external_id": "R-1", "amount_minor": 500_000, "refunded_at": ago(1)}
    batch = [
        order(
            "R-ORDER",
            ordered_at=ago(2),
            value_minor=1_000_000,
            customer={"email": "r@example.test"},
            refunds=[refund],
        )
    ]
    assert (await s.send(key, "orders", {"orders": batch})).status_code == 200
    assert [b["points"] for b in await s.get("/loyalty-programme/balances")] == [50]


async def test_a_refund_after_a_redemption_never_leaves_a_negative_balance(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    url = await _active(client, s)
    key = await s.issue()
    who = {"email": "two@example.test"}
    first = order("T-1", ordered_at=ago(3), value_minor=200_000, customer=who)
    assert (await s.send(key, "orders", {"orders": [first]})).status_code == 200
    adjust = f"{url}/adjustments"
    r = await client.post(
        adjust, json={"customer": who, "points": -20, "note": "Goa trip"}, headers=auth(s.owner)
    )
    assert (r.status_code, r.json()["points"]) == (201, 0), r.text
    refund = {"external_id": "R-T1", "amount_minor": 200_000, "refunded_at": ago(1)}
    again = [{**first, "refunds": [refund]}]
    assert (await s.send(key, "orders", {"orders": again})).status_code == 200
    assert (await s.send(key, "orders", {"orders": again})).status_code == 200  # no change
    r = await client.post(
        adjust, json={"customer": who, "points": 0, "note": "a look"}, headers=auth(s.owner)
    )
    assert r.status_code == 422, r.text
    r = await client.post(
        adjust, json={"customer": who, "points": 5, "note": "goodwill"}, headers=auth(s.owner)
    )
    assert (r.status_code, r.json()["points"]) == (201, 5), r.text
    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        kinds = sorted(
            (e.kind, e.points, e.note)
            for e in await session.scalars(select(LoyaltyEntry))
            if e.kind != "earn"
        )
    assert kinds == [
        ("adjust", -20, "Goa trip"),
        ("adjust", 5, "goodwill"),
        ("adjust", 20, loyalty.SPENT_NOTE),
        ("reverse", -20, None),
    ]


async def test_a_refund_after_the_points_lapsed_takes_nothing_more(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    url = f"{s.base}/loyalty-programme"
    assert (await client.put(url, json=terms(), headers=auth(s.owner))).status_code == 201
    key = await s.issue()
    c = {"email": "c@example.test"}
    old = [order("C-OLD", ordered_at=ago(400), customer=c)]
    assert (await s.send(key, "orders", {"orders": old})).status_code == 200
    r = await client.post(f"{url}/status", json={"status": "active"}, headers=auth(s.owner))
    assert r.status_code == 200, r.text  # the 125 points lapse at once (365 days)

    refund = {"external_id": "R-1", "amount_minor": 1_250_000, "refunded_at": ago(1)}
    refunded = [order("C-OLD", ordered_at=ago(400), customer=c, refunds=[refund])]
    assert (await s.send(key, "orders", {"orders": refunded})).status_code == 200
    new = [order("C-NEW", ordered_at=ago(1), customer=c)]
    assert (await s.send(key, "orders", {"orders": new})).status_code == 200
    assert (await s.send(key, "orders", {"orders": refunded})).status_code == 200

    balances = [(b["points"], b["tier"]) for b in await s.get("/loyalty-programme/balances")]
    assert balances == [(125, "Gold")]  # the new order's points are all there
    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        kinds = [
            (e.kind, e.points)
            for e in await session.scalars(
                select(LoyaltyEntry).order_by(LoyaltyEntry.created_at, LoyaltyEntry.id)
            )
        ]
    assert kinds == [("earn", 125), ("expire", -125), ("earn", 125)]
