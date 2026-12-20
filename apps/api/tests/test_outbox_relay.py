"""The outbox relay (ORCHESTRATION_DESIGN.md §2): its own role reads every organization's
events and can only mark them relayed; batches are delivered in id order, at least once, and
two relays never hold the same event."""

import asyncio
import json
from typing import cast
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.expression import Executable
from temporalio.client import Client

from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.orchestration.relay import Relay, backoff
from mos.outbox import service as outbox
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import UndeliverableError, envelope, relay_batch
from mos.outbox.stream import stream_key
from mos.tenancy.service import CreatedOrganization
from tests.conftest import DbHandles, TwoTenants

Maker = async_sessionmaker[AsyncSession]


def system(tenant: CreatedOrganization) -> OrgContext:
    return OrgContext(org_id=tenant.organization.id, actor_type="system", actor_id=None)


async def emit(test_db: DbHandles, tenant: CreatedOrganization) -> UUID:
    ctx = system(tenant)
    async with tenant_session(ctx, test_db.app_maker) as session:
        event = await outbox.emit(
            session, ctx, "test.relayed", "organization", ctx.org_id, {"n": 1}
        )
        return event.id


async def drain(relay_maker: Maker) -> None:
    """Mark everything earlier tests left pending, so a test sees only its own events."""

    async def ignore(_: OutboxEvent) -> None:
        return None

    while await relay_batch(relay_maker, ignore, limit=1000):
        pass


async def pending(test_db: DbHandles, ids: list[UUID]) -> set[UUID]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            select(OutboxEvent.id).where(OutboxEvent.id.in_(ids), OutboxEvent.relayed_at.is_(None))
        )
        return set(rows.scalars().all())


@pytest.mark.integration
async def test_the_relay_role_reads_every_org_and_only_marks_events(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    a, b = await emit(test_db, two_tenants.a), await emit(test_db, two_tenants.b)
    async with relay_maker() as session:
        seen = await session.scalars(select(OutboxEvent.id).where(OutboxEvent.id.in_([a, b])))
        assert set(seen.all()) == {a, b}
    denied: list[Executable] = [
        update(OutboxEvent).where(OutboxEvent.id == a).values(data={}),
        delete(OutboxEvent).where(OutboxEvent.id == a),
        text("SELECT 1 FROM organization"),
        text("SELECT 1 FROM audit_event"),
    ]
    for statement in denied:
        with pytest.raises(DBAPIError, match="permission denied"):
            async with relay_maker() as session, session.begin():
                await session.execute(statement)
    mark = update(OutboxEvent).execution_options(synchronize_session=False)
    async with relay_maker() as session, session.begin():
        done = await session.execute(mark.where(OutboxEvent.id == a).values(relayed_at=func.now()))
        assert done.rowcount == 1  # type: ignore[attr-defined]
    async with relay_maker() as session, session.begin():
        # Marked once: a relayed event cannot be marked again or made pending.
        again = await session.execute(mark.where(OutboxEvent.id == a).values(relayed_at=None))
        assert again.rowcount == 0  # type: ignore[attr-defined]
    with pytest.raises(DBAPIError, match="row-level security"):
        async with relay_maker() as session, session.begin():
            await session.execute(mark.where(OutboxEvent.id == b).values(relayed_at=None))
    # The app role stays append-only: it cannot mark its own events delivered.
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(system(two_tenants.b), test_db.app_maker) as session:
            await session.execute(mark.where(OutboxEvent.id == b).values(relayed_at=func.now()))
    assert await pending(test_db, [a, b]) == {b}


@pytest.mark.integration
async def test_events_are_delivered_in_id_order_then_marked(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    await drain(relay_maker)
    ids = [await emit(test_db, t) for t in (two_tenants.a, two_tenants.b, two_tenants.a)]
    seen: list[UUID] = []

    async def collect(event: OutboxEvent) -> None:
        seen.append(event.id)

    assert await relay_batch(relay_maker, collect, limit=2) == 2
    assert await relay_batch(relay_maker, collect, limit=2) == 1
    assert await relay_batch(relay_maker, collect, limit=2) == 0
    assert seen == sorted(ids)
    assert await pending(test_db, ids) == set()


@pytest.mark.integration
async def test_a_failed_delivery_leaves_the_batch_pending(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    await drain(relay_maker)
    ids = sorted([await emit(test_db, two_tenants.a) for _ in range(3)])
    calls: list[UUID] = []

    async def flaky(event: OutboxEvent) -> None:
        calls.append(event.id)
        if len(calls) == 2:
            raise ConnectionError("stream unavailable")

    with pytest.raises(ConnectionError):
        await relay_batch(relay_maker, flaky)
    assert await pending(test_db, ids) == set(ids)
    assert await relay_batch(relay_maker, flaky) == 3
    # At least once: the first event was delivered again with its batch.
    assert calls == [*ids[:2], *ids]
    assert await pending(test_db, ids) == set()


@pytest.mark.integration
async def test_an_event_that_can_never_be_delivered_is_set_aside_and_the_rest_go_on(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    # Regression: one such event failed its batch on every try, so no later event of any
    # organization was ever delivered.
    await drain(relay_maker)
    ids = sorted([await emit(test_db, t) for t in (two_tenants.a, two_tenants.b, two_tenants.a)])
    seen: list[UUID] = []

    async def deliver(event: OutboxEvent) -> None:
        if event.id == ids[0]:
            raise UndeliverableError("ValueError: integration event has no brand " + "x" * 400)
        seen.append(event.id)

    assert await relay_batch(relay_maker, deliver) == 3
    assert seen == ids[1:]
    assert await pending(test_db, ids) == set()
    assert await relay_batch(relay_maker, deliver) == 0
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            select(OutboxEvent.id, OutboxEvent.relay_error).where(OutboxEvent.id.in_(ids))
        )
        reasons = dict(rows.tuples().all())
    assert reasons[ids[1]] is None
    assert reasons[ids[2]] is None
    aside = reasons[ids[0]]
    assert aside is not None
    assert aside.startswith("ValueError: integration event has no brand")
    assert len(aside) == 300


@pytest.mark.integration
async def test_the_relay_sets_aside_an_event_whose_content_makes_no_request(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    await drain(relay_maker)
    ctx = system(two_tenants.a)
    async with tenant_session(ctx, test_db.app_maker) as session:
        # A backfill that names no window, and a connection without a brand.
        broken = await outbox.emit(
            session, ctx, "integration.backfill_requested", "integration_account", ctx.org_id, {}
        )
        brandless = await outbox.emit(
            session, ctx, "integration.connected", "integration_account", ctx.org_id, {}
        )
    after = await emit(test_db, two_tenants.b)
    redis = Redis.from_url(str(get_settings().redis_url))
    try:
        relay = Relay(redis, cast(Client, None), "q", 1000)
        assert await relay_batch(relay_maker, relay.deliver) == 3
    finally:
        await redis.aclose()
    assert await pending(test_db, [broken.id, brandless.id, after]) == set()
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            select(OutboxEvent.id, OutboxEvent.relay_error).where(
                OutboxEvent.id.in_([broken.id, brandless.id, after])
            )
        )
        reasons = dict(rows.tuples().all())
    assert reasons[after] is None
    assert (reasons[broken.id] or "").startswith(("ValueError", "KeyError"))
    assert (reasons[brandless.id] or "").startswith("ValueError")


@pytest.mark.integration
async def test_two_relays_never_hold_the_same_event(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    await drain(relay_maker)
    ids = sorted([await emit(test_db, two_tenants.b) for _ in range(4)])
    first: list[UUID] = []
    second: list[UUID] = []
    holding, release = asyncio.Event(), asyncio.Event()

    async def slow(event: OutboxEvent) -> None:
        first.append(event.id)
        holding.set()
        await release.wait()

    async def fast(event: OutboxEvent) -> None:
        second.append(event.id)

    running = asyncio.create_task(relay_batch(relay_maker, slow, limit=2))
    await asyncio.wait_for(holding.wait(), timeout=10)
    assert await relay_batch(relay_maker, fast) == 2
    release.set()
    assert await running == 2
    assert (first, second) == (ids[:2], ids[2:])


def decoded(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


@pytest.mark.integration
async def test_events_reach_the_organization_stream(
    test_db: DbHandles, relay_maker: Maker, two_tenants: TwoTenants
) -> None:
    await drain(relay_maker)
    event_id = await emit(test_db, two_tenants.a)
    redis = Redis.from_url(str(get_settings().redis_url))
    key = stream_key(two_tenants.a.organization.id)
    # Only approval events reach Temporal, so this relay never calls the client.
    relay = Relay(redis, cast(Client, object()), "unused", maxlen=100)
    try:
        assert await relay_batch(relay_maker, relay.deliver) == 1
        entries = await redis.xrange(key)
        assert entries is not None
        assert len(entries) == 1
        raw = entries[0][1]
        assert raw is not None
        fields = {decoded(k): decoded(v) for k, v in raw.items()}
        assert fields["id"] == str(event_id)
        published = json.loads(fields["event"])
        async with relay_maker() as session:
            stored = await session.get(OutboxEvent, event_id)
            assert stored is not None
            assert published == envelope(stored)
        assert published["eventType"] == "test.relayed"
        assert published["orgId"] == str(two_tenants.a.organization.id)
        assert published["actor"] == {"type": "system", "ref": None}
        assert published["data"] == {"n": 1}
        assert await redis.xlen(stream_key(two_tenants.b.organization.id)) == 0
    finally:
        await redis.delete(key)
        await redis.aclose()


def test_failures_back_off_up_to_a_minute() -> None:
    assert backoff(0, 1.0) == 1.0
    assert [backoff(n, 1.0) for n in (1, 2, 3)] == [2.0, 4.0, 8.0]
    assert backoff(20, 1.0) == 60.0
