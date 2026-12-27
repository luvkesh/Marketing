"""Orders are taken in batches (t2-1 round 3) with the same results as one by one: the same
outcomes, refusals, line numbers, references, touchpoints, shares and refunds, for a file
and for the signed API's items, whatever the batch size."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import customers, imports, ingest
from mos.core.config import Settings
from mos.core.db import OrgContext, set_tenant
from mos.vault import secrets
from mos.vault.keys import build_secret_keyring
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.test_commerce_ingest import Shop, shop

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
KEYRING = build_secret_keyring(Settings(environment="ci"))


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def one_by_one(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    items: Sequence[ingest.OrderIn],
    received: ingest.Received,
    *,
    now: datetime,
) -> ingest.Received:
    """``ingest.orders`` as it was before batches: each item in its own savepoint."""
    refs = ingest._RefKey(session, ctx, keyring)
    await refs.prepare(any(i.customer is not None and i.customer.given() for i in items))
    for item in items:
        try:
            async with session.begin_nested():
                result = await ingest._order(session, ctx, brand_id, item, received, refs, now)
        except ingest.ItemError as exc:
            result = ingest.ItemResult(
                item.external_id[:200], "rejected", code=exc.code, detail=str(exc)
            )
        received.results.append(result)
    return received


SNAPSHOT = {
    "orders": """SELECT external_id, source, content_hash, ordered_at, currency, value_minor,
        refunded_minor, margin_minor, customer_ref, referral_code, data_realm,
        imported_by IS NOT NULL, created_at = updated_at
        FROM customer_order WHERE brand_id = :b ORDER BY external_id""",
    "touchpoints": """SELECT o.external_id, t.position, t.occurred_at, t.utm_source,
        t.utm_medium, t.utm_campaign, t.utm_content, t.utm_term, t.click_id_kind, t.click_id,
        t.channel, t.campaign_ref, t.content_ref
        FROM order_touchpoint t JOIN customer_order o ON o.id = t.order_id
        WHERE t.brand_id = :b ORDER BY o.external_id, t.position""",
    "shares": """SELECT o.external_id, t.position, a.model, a.share_num, a.share_den,
        a.method, a.lookback_days
        FROM attribution_record a JOIN customer_order o ON o.id = a.order_id
        JOIN order_touchpoint t ON t.id = a.touchpoint_id
        WHERE a.brand_id = :b ORDER BY o.external_id, a.model, t.position""",
    "refunds": """SELECT o.external_id, r.external_id, r.amount_minor, r.refunded_at
        FROM order_refund r JOIN customer_order o ON o.id = r.order_id
        WHERE o.brand_id = :b ORDER BY o.external_id, r.external_id""",
}


async def snapshot(session: AsyncSession, brand_id: UUID) -> dict[str, list[tuple[Any, ...]]]:
    return {
        name: [tuple(r) for r in await session.execute(text(sql), {"b": brand_id})]
        for name, sql in SNAPSHOT.items()
    }


async def contact(s: Shop, **body: Any) -> None:
    r = await s.client.post(f"{s.base}/contacts", json=body, headers=auth(s.owner))
    assert r.status_code == 201, r.text


def at(day: int, hour: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


def item(external_id: str, **fields: Any) -> ingest.OrderIn:
    return ingest.OrderIn(
        **{
            "external_id": external_id,
            "ordered_at": at(10),
            "currency": "INR",
            "value_minor": 100_000,
            **fields,
        }
    )


def who(**fields: str) -> customers.CustomerIn:
    return customers.CustomerIn(**fields)


def touch(day: int, url: str) -> ingest.TouchpointRaw:
    return ingest.TouchpointRaw(at(day), {}, url)


# What the brand had before: references in use by an order and a checkout, an order with a
# refund, one in another realm, one from a payment link.
EARLIER: list[tuple[ingest.Received, list[ingest.OrderIn]]] = [
    (
        ingest.Received("api", "live"),
        [
            item("OLD-1", customer=who(email="asha@example.com")),
            item(
                "OLD-2",
                customer=who(id="shop-77", phone="+91 99000 11111"),
                refunds=(ingest.RefundIn("R-1", 10_000, at(11)),),
            ),
            item("OLD-3"),
            item("OLD-4", customer=who(phone="9900022222")),
        ],
    ),
    (ingest.Received("api", "test"), [item("OLD-T")]),
    (ingest.Received("paylink", "live"), [item("OLD-P", value_minor=5_000)]),
]

ITEMS: list[ingest.OrderIn] = [
    # New, matched to contacts by email, by phone, by both; new customers; a shop id only.
    item("N-1", customer=who(email="Ravi@Example.com")),
    item("N-2", customer=who(phone="99000 33333")),
    item("N-3", customer=who(email="new.person@example.com", phone="9900044444")),
    item("N-4", customer=who(id="shop-77")),  # in use by OLD-2
    item("N-5", customer=who(id="shop-88", email="asha@example.com")),  # asha in use
    item("N-6", customer=who(id="shop-99")),
    item("N-7", customer=who(id="shop-99", email="meera@example.com")),  # shop-99 by N-6
    item("N-8", customer=who(email="meera@example.com")),  # N-7 kept shop-99, not meera
    item("N-9", customer=who(email="ravi@example.com", phone="9900033333")),
    # Touchpoints: in and out of the lookback, several, with UTM and click ids.
    item(
        "T-1",
        touchpoints=(
            touch(9, "https://x.test/?utm_source=google&utm_medium=cpc&gclid=g1"),
            touch(1, "https://x.test/?utm_source=old"),
            touch(5, "https://x.test/?utm_source=facebook&utm_medium=paid&fbclid=f1"),
        ),
        referral_code="asha-10",
    ),
    item("T-2", ordered_at=at(3), touchpoints=(touch(4, "https://x.test/?utm_source=late"),)),
    # Refunds on a new order: within and past the value.
    item(
        "F-1", refunds=(ingest.RefundIn("R-1", 20_000, at(11)), ingest.RefundIn("R-2", 1, at(12)))
    ),
    item("F-2", value_minor=100, refunds=(ingest.RefundIn("R-1", 101, at(11)),)),
    # Already received: unchanged, a new refund, the same refund, another amount, past the
    # value, another value, another customer, no customer now, another realm, a payment.
    item("OLD-1", customer=who(email="ASHA@example.com")),
    item(
        "OLD-2",
        customer=who(id="shop-77"),
        refunds=(ingest.RefundIn("R-1", 10_000, at(11)), ingest.RefundIn("R-2", 5_000, at(12))),
    ),
    item("OLD-3", refunds=(ingest.RefundIn("X-1", 100_001, at(12)),)),
    item("OLD-4", customer=who(phone="+919900022222"), refunds=(ingest.RefundIn("X", 5, at(12)),)),
    item("OLD-2", customer=who(id="shop-77"), refunds=(ingest.RefundIn("R-1", 9_999, at(11)),)),
    item("OLD-1", value_minor=1),
    item("OLD-3", customer=who(email="someone@example.com")),
    item("OLD-4"),
    item("OLD-T"),
    item("OLD-P", value_minor=5_000),
    # Refused before any lookup, and an unreadable customer.
    item("BAD-1", currency="XXX"),
    item("BAD-2", ordered_at=at(25)),
    item("BAD-3", customer=who(email="not an address")),
    item("  "),
    # The same id twice in one call: the second is a duplicate (or a change) of the first.
    item("D-1", customer=who(email="dup@example.com")),
    item("D-1", customer=who(email="dup@example.com")),
    item("D-2", refunds=(ingest.RefundIn("R-1", 100, at(11)),)),
    item(" D-2", refunds=(ingest.RefundIn("R-1", 100, at(11)), ingest.RefundIn("R-2", 1, at(12)))),
    item("D-3", value_minor=-1),
    item("D-3"),
    item("D-3", value_minor=2),
]

FILE = (
    (
        "order_id,ordered_at,currency,value,margin,customer_id,email,phone,"
        "refund_id,refund_amount,refunded_at,landing_url,utm_source,gclid,touched_at\n"
    )
    + """C-1,2026-12-05,INR,"1,250.50",200,,ravi@example.com,,,,,https://x.test/?utm_source=google&utm_medium=cpc,,,
C-2,2026-12-05T18:30:00,INR,999,,,,99000 33333,R-1,100.25,2026-12-06,,,,
C-2,2026-12-05T18:30:00,INR,999,,,,99000 33333,R-2,50,2026-12-07,,,,
C-3,2026-12-06,INR,10.555,,,,,,,,,,,
C-4,not a date,INR,10,,,,,,,,,,,
OLD-1,2026-12-10T15:30:00,INR,1000,,,asha@example.com,,,,,,,,
OLD-2,2026-12-10T15:30:00,INR,1000,,shop-77,,,R-3,1,2026-12-12,,,,
OLD-3,2026-12-10T15:30:00,INR,999,,,,,,,,,,,
C-5,2026-12-07,INR,500,,shop-55,new.person@example.com,,,,,,facebook,g-5,2026-12-01
C-6,2026-12-07,INR,500,-20,,bad@,,,,,,,,
C-7,2026-12-07,INR,500,,,,,X,600,2026-12-08,,,,
C-2,2026-12-05T18:30:00,INR,998,,,,,R-3,1,2026-12-07,,,,
"""
)


async def prepared(s: Shop, client: AsyncClient) -> tuple[OrgContext, UUID]:
    await contact(s, email="ravi@example.com", phone="+91 99000 33333")
    await contact(s, email="meera@example.com")
    await contact(s, phone="+91 99000 44444")
    await contact(s, email="asha@example.com", phone="+91 99000 55555")
    user = await user_id_of(client, s.owner)
    ctx = OrgContext(UUID(s.org), "user", user, user_id=user, role="owner")
    return ctx, UUID(s.brand)


async def session_for(test_db: DbHandles, ctx: OrgContext) -> AsyncIterator[AsyncSession]:
    async with test_db.app_maker() as session, session.begin():
        await set_tenant(session, ctx.org_id, ctx.user_id)
        yield session


async def earlier(test_db: DbHandles, ctx: OrgContext, brand_id: UUID) -> None:
    async for session in session_for(test_db, ctx):
        for received, items in EARLIER:
            await one_by_one(session, ctx, KEYRING, brand_id, items, received, now=NOW)
            assert {r.outcome for r in received.results} == {"created"}, received.results
        await ingest.checkouts(
            session,
            ctx,
            KEYRING,
            brand_id,
            [ingest.CheckoutIn("CK-1", at(2), "INR", 100, who(phone="9900044444"))],
            ingest.Received("api", "live"),
            now=NOW,
        )


async def twice(
    test_db: DbHandles,
    ctx: OrgContext,
    brand_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    run: Any,
) -> list[tuple[Any, dict[str, list[tuple[Any, ...]]]]]:
    """``run(session)`` one by one, then batched (2 a batch, then the default), each in a
    transaction that is rolled back; what each gave and left."""
    out = []
    for size in (None, 2, ingest.BATCH):
        with monkeypatch.context() as m:
            if size is None:
                m.setattr(ingest, "orders", one_by_one)
            else:
                m.setattr(ingest, "BATCH", size)
            async for session in session_for(test_db, ctx):
                result = await run(session)
                out.append((result, await snapshot(session, brand_id)))
                await session.rollback()
    return out


async def test_batched_orders_give_what_one_by_one_gave(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await shop(client, test_db)
    ctx, brand_id = await prepared(s, client)
    await earlier(test_db, ctx, brand_id)

    async def run(session: AsyncSession) -> list[tuple[Any, ...]]:
        received = await ingest.orders(
            session, ctx, KEYRING, brand_id, ITEMS, ingest.Received("api", "live"), now=NOW
        )
        return [
            (r.external_id, r.outcome, r.id is not None, r.code, r.detail, r.refunds_added)
            for r in received.results
        ]

    (old, old_rows), *batched = await twice(test_db, ctx, brand_id, monkeypatch, run)
    for new, new_rows in batched:
        assert new == old
        assert new_rows == old_rows
    outcomes = [o[1] for o in old]
    assert {o: outcomes.count(o) for o in set(outcomes)} == {
        "created": 15,
        "duplicate": 2,
        "updated": 3,
        "rejected": 14,
    }, old
    # The cases are there: matched to a contact, by an earlier order and by an item before.
    refs = {r[0]: r[8] for r in old_rows["orders"]}
    assert refs["N-1"] == refs["N-2"] == refs["N-9"]
    assert refs["N-4"] == refs["OLD-2"]
    assert refs["N-5"] == refs["OLD-1"]
    assert refs["N-6"] == refs["N-7"]  # an item before used shop-99
    assert refs["N-8"] not in (None, refs["N-7"])
    assert refs["N-3"] is not None
    assert refs["D-1"] is not None
    # T-1's oldest touchpoint is past the lookback; T-2's came after the order.
    assert len(old_rows["touchpoints"]) == 4
    assert len(old_rows["shares"]) == 5
    assert len(old_rows["refunds"]) == 7


async def test_a_batched_file_gives_what_one_by_one_gave(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await shop(client, test_db)
    ctx, brand_id = await prepared(s, client)
    await earlier(test_db, ctx, brand_id)

    async def run(session: AsyncSession) -> imports.ImportResult:
        return await imports.run(
            session,
            ctx,
            KEYRING,
            brand_id,
            "orders",
            FILE,
            time_zone="Asia/Kolkata",
            default_calling_code="91",
            now=NOW,
        )

    (old, old_rows), *batched = await twice(test_db, ctx, brand_id, monkeypatch, run)
    for new, new_rows in batched:
        assert (new.created, new.duplicate, new.updated, new.refunds_added) == (
            old.created,
            old.duplicate,
            old.updated,
            old.refunds_added,
        )
        assert new.invalid == old.invalid
        assert len(new.ids) == len(old.ids)
        assert new_rows == old_rows
    assert (old.created, old.duplicate, old.updated, old.refunds_added) == (3, 1, 1, 3), old
    assert [p.line for p in old.invalid] == [5, 6, 9, 11, 12, 13], old.invalid
    assert len(old_rows["touchpoints"]) == 2


async def test_an_order_stored_meanwhile_sends_the_batch_one_by_one(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another request stores an order between the batch's read and its insert: the
    batch's inserts are undone and each item is taken one by one."""
    s = await shop(client, test_db)
    ctx, brand_id = await prepared(s, client)
    lookups = ingest._lookups

    async def late(*args: Any) -> Any:
        found = await lookups(*args)
        session: AsyncSession = args[0]
        await one_by_one(
            session,
            ctx,
            KEYRING,
            brand_id,
            [item("RACE-2")],
            ingest.Received("api", "live"),
            now=NOW,
        )
        return found

    monkeypatch.setattr(ingest, "_lookups", late)
    async for session in session_for(test_db, ctx):
        received = await ingest.orders(
            session,
            ctx,
            KEYRING,
            brand_id,
            [item("RACE-1"), item("RACE-2"), item("RACE-3")],
            ingest.Received("api", "live"),
            now=NOW + timedelta(seconds=1),
        )
        assert [r.outcome for r in received.results] == ["created", "duplicate", "created"]
        rows = await snapshot(session, brand_id)
        assert [r[0] for r in rows["orders"]] == ["RACE-1", "RACE-2", "RACE-3"]
