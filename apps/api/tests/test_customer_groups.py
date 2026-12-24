"""Customer groups by recency, frequency and value (backlog H.1.1, H.1.2)."""

from collections.abc import AsyncIterator
from typing import Any, get_args
from uuid import UUID

import pytest
from httpx import AsyncClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select

from mos.api.customer_group_routes import GroupKey
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.customers import rfm
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_commerce_ingest import order, shop


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


# --- scores and groups (unit) ---------------------------------------------------------------


def stats(ref: str, recency: int, frequency: int, value: int) -> rfm.CustomerStats:
    return rfm.CustomerStats(ref, recency, frequency, value)


def test_every_group_key_is_in_the_api() -> None:
    assert set(get_args(GroupKey)) == set(rfm.GROUP_KEYS)


def test_too_few_customers_have_no_groups() -> None:
    assert rfm.score([stats(f"c{i}", i, 1, 100) for i in range(rfm.MIN_CUSTOMERS - 1)]) is None


def test_scores_rank_customers_and_name_their_groups() -> None:
    customers = [
        stats(f"c{i:02}", recency=i * 30, frequency=10 - i, value=(10 - i) * 1000)
        for i in range(10)
    ]
    scored = rfm.score(customers)
    assert scored is not None
    by_ref = {s.stats.customer_ref: s for s in scored}
    best, worst = by_ref["c00"], by_ref["c09"]
    assert (best.r, best.f, best.m, best.group) == (5, 5, 5, "champions")
    assert (worst.r, worst.f, worst.m, worst.group) == (1, 1, 1, "hibernating")


def test_a_recent_first_order_is_new_and_old_big_spenders_cant_be_lost() -> None:
    assert rfm.group_of(5, 1, 3) == "new"
    assert rfm.group_of(1, 5, 5) == "cant_lose"
    assert rfm.group_of(2, 3, 2) == "at_risk"
    assert rfm.group_of(3, 2, 3) == "need_attention"


@given(
    st.lists(
        st.tuples(st.integers(0, 400), st.integers(1, 30), st.integers(0, 10**9)),
        min_size=rfm.MIN_CUSTOMERS,
        max_size=60,
    ),
    st.randoms(),
)
def test_equal_customers_score_alike_whatever_the_order(
    rows: list[tuple[int, int, int]], rnd: Any
) -> None:
    customers = [stats(f"c{i}", *row) for i, row in enumerate(rows)]
    shuffled = customers[:]
    rnd.shuffle(shuffled)
    a = {s.stats.customer_ref: (s.r, s.f, s.m) for s in rfm.score(customers) or []}
    b = {s.stats.customer_ref: (s.r, s.f, s.m) for s in rfm.score(shuffled) or []}
    assert a == b
    for x in customers:
        for y in customers:
            if (x.recency_days, x.frequency, x.value_minor) == (
                y.recency_days,
                y.frequency,
                y.value_minor,
            ):
                assert a[x.customer_ref] == a[y.customer_ref]
    assert all(1 <= v <= 5 for t in a.values() for v in t)


# --- snapshots through the API --------------------------------------------------------------


def orders_for(n: int) -> list[dict[str, Any]]:
    """Customer i placed i + 1 orders, the newest i days before 2026-12-15, worth 1,000
    rupees each; customer 0 is the best on every measure."""
    out: list[dict[str, Any]] = []
    for i in range(n):
        for k in range(n - i):
            out.append(
                order(
                    f"O-{i}-{k}",
                    ordered_at=f"2026-12-{14 - i - k:02}T10:00:00+05:30",
                    value_minor=100_000,
                    customer={"email": f"guest{i}@example.test"},
                )
            )
    return out


async def test_a_snapshot_sorts_customers_after_refunds_and_counts_what_it_left_out(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    batch = orders_for(12)
    extra = [
        order("NO-CUSTOMER", value_minor=5_000),
        order("USD-1", currency="USD", customer={"email": "guest0@example.test"}),
        order(
            "REFUNDED",
            customer={"email": "guest11@example.test"},
            refunds=[
                {
                    "external_id": "R",
                    "amount_minor": 1_250_000,
                    "refunded_at": "2026-12-11T08:00:00Z",
                }
            ],
        ),
    ]
    for start in range(0, len(batch), 50):
        r = await s.send(key, "orders", {"orders": batch[start : start + 50]})
        assert r.status_code == 200, r.text
    assert (await s.send(key, "orders", {"orders": extra})).status_code == 200

    r = await client.post(
        f"{s.base}/customer-groups/snapshots",
        json={"as_of": "2026-12-15", "window_days": 365},
        headers=auth(s.owner),
    )
    assert r.status_code == 201, r.text
    snap = r.json()
    assert (snap["status"], snap["reason"], snap["currency"]) == ("ready", None, "INR")
    assert snap["rule_version"] == "rfm@1"
    assert snap["customers"] == 12
    assert snap["orders"] == sum(range(1, 13))
    assert snap["left_out"] == {"no_customer": 1, "other_currency": 1, "refunded": 1}
    groups = {g["key"]: g for g in snap["groups"]}
    assert set(groups) == set(rfm.GROUP_KEYS)
    assert sum(int(g["customers"]["value"]) for g in groups.values()) == 12
    champions = groups["champions"]
    assert champions["customers"]["classification"] == "calculated"
    assert champions["value"]["currency"] == "INR"
    assert champions["label"] == "Best customers"

    members = await s.get(f"/customer-groups/snapshots/{snap['id']}/members?group=champions")
    assert members["total"] == int(champions["customers"]["value"]) >= 1
    top = members["members"][0]
    assert top["group"] == "champions"
    assert "@" not in str(members)  # references only, never an address
    assert (top["frequency"], top["value_minor"]) == (12, 1_200_000)

    listed = await s.get("/customer-groups/snapshots")
    assert [x["id"] for x in listed] == [snap["id"]]

    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "customer_groups.snapshot_made")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(e.data["status"], e.data["customers"]) for e in events] == [("ready", 12)]


async def test_no_orders_or_too_few_customers_is_unavailable_not_zero(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    r = await client.post(f"{s.base}/customer-groups/snapshots", json={}, headers=auth(s.owner))
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["groups"]) == ("unavailable", [])
    assert "no orders" in r.json()["reason"]

    key = await s.issue()
    await s.send(key, "orders", {"orders": orders_for(3)})
    r = await client.post(
        f"{s.base}/customer-groups/snapshots",
        json={"as_of": "2026-12-15"},
        headers=auth(s.owner),
    )
    assert (r.json()["status"], r.json()["customers"]) == ("unavailable", 3)
    assert "fewer than 10 customers" in r.json()["reason"]
    members = await s.get(f"/customer-groups/snapshots/{r.json()['id']}/members")
    assert members == {"total": 0, "members": []}


async def test_viewers_read_groups_but_only_writers_make_them(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    owner_id = UUID((await client.get("/api/v1/me", headers=auth(s.owner))).json()["id"])
    viewer, _ = await add_member(test_db, UUID(s.org), owner_id, "viewer")
    r = await client.post(f"{s.base}/customer-groups/snapshots", json={}, headers=auth(viewer))
    assert r.status_code == 403, r.text
    r = await client.get(f"{s.base}/customer-groups/snapshots", headers=auth(viewer))
    assert r.status_code == 200, r.text


async def test_a_snapshot_refuses_a_future_day_and_a_made_up_currency(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    url = f"{s.base}/customer-groups/snapshots"
    r = await client.post(url, json={"as_of": "2999-06-30"}, headers=auth(s.owner))
    assert (r.status_code, r.json()["code"]) == (422, "as_of_in_future"), r.text
    r = await client.post(url, json={"currency": "XYZ"}, headers=auth(s.owner))
    assert r.status_code == 422, r.text
    r = await client.post(url, json={"currency": "USD"}, headers=auth(s.owner))
    assert r.status_code == 201, r.text


def test_group_meanings_say_they_are_relative_to_the_other_customers() -> None:
    # Scores are ranks among the brand's customers, never fixed days or counts (t5-9).
    for rule in rfm.RULES:
        assert "most" in rule.meaning, rule.group
        assert "long ago" not in rule.meaning
        assert "not lately" not in rule.meaning
