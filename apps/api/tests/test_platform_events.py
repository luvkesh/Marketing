"""Event delivery for the platform operator: how far behind the relay is, the events it set
aside, and sending one again (``/admin/v1/events``; migration 0216)."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, set_tenant, tenant_session
from mos.core.ids import uuid7
from mos.outbox import service as outbox
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import UndeliverableError, relay_batch
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_sub
from tests.test_api_governance import Org
from tests.test_execution_tokens import make_org

pytestmark = pytest.mark.integration

ADMIN = "platform-operator"
Maker = async_sessionmaker[AsyncSession]


@pytest.fixture
async def client(test_db: DbHandles, platform_maker: Maker) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def emit(test_db: DbHandles, org: Org) -> UUID:
    ctx = OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        event = await outbox.emit(
            session, ctx, "test.relayed", "organization", org.org_id, {"private": "never served"}
        )
        return event.id


async def set_aside(relay_maker: Maker, event_id: UUID) -> None:
    """Run the relay over everything pending; it cannot deliver ``event_id``."""

    async def deliver(event: OutboxEvent) -> None:
        if event.id == event_id:
            raise UndeliverableError("ValueError: integration event has no brand")

    while await relay_batch(relay_maker, deliver, limit=1000):
        pass


async def state(test_db: DbHandles, event_id: UUID) -> tuple[bool, str | None]:
    async with test_db.owner_engine.connect() as conn:
        relayed_at, error = (
            await conn.execute(
                select(OutboxEvent.relayed_at, OutboxEvent.relay_error).where(
                    OutboxEvent.id == event_id
                )
            )
        ).one()
    return relayed_at is not None, error


async def test_only_the_operator_sees_event_delivery(client: AsyncClient) -> None:
    assert (await client.get("/admin/v1/events")).status_code == 401
    product = await client.get("/admin/v1/events", headers=auth(ADMIN, mfa=True))
    assert product.status_code == 401
    stranger = await client.get("/admin/v1/events", headers=admin_auth(new_sub()))
    assert (stranger.status_code, stranger.json()["code"]) == (403, "not_platform_admin")
    refused = await client.post(
        f"/admin/v1/events/{uuid7()}/redeliver", json={"reason": "Cause fixed"}
    )
    assert refused.status_code == 401


async def test_the_operator_sees_the_wait_and_what_was_set_aside(
    client: AsyncClient, test_db: DbHandles, relay_maker: Maker
) -> None:
    org: Org = await make_org(client)
    bad = await emit(test_db, org)
    await set_aside(relay_maker, bad)
    caught_up = (await client.get("/admin/v1/events", headers=admin_auth(ADMIN))).json()
    # Nothing waits: no wait to report (missing is not zero).
    assert (caught_up["pending"], caught_up["oldest_pending_at"], caught_up["lag_seconds"]) == (
        0,
        None,
        None,
    )
    assert caught_up["set_aside_total"] >= 1
    row = next(r for r in caught_up["set_aside"] if r["id"] == str(bad))
    assert row["organization_id"] == str(org.org_id)
    assert (row["event_type"], row["entity_type"]) == ("test.relayed", "organization")
    assert row["relay_error"] == "ValueError: integration event has no brand"
    assert row["set_aside_at"] >= row["occurred_at"]
    assert "data" not in row
    assert "never served" not in str(caught_up)

    waiting = await emit(test_db, org)
    behind = (await client.get("/admin/v1/events", headers=admin_auth(ADMIN))).json()
    assert behind["pending"] == 1
    assert behind["oldest_pending_at"] is not None
    assert behind["lag_seconds"] >= 0
    assert str(waiting) not in {r["id"] for r in behind["set_aside"]}


async def test_a_set_aside_event_is_sent_again_and_the_organization_log_says_so(
    client: AsyncClient, test_db: DbHandles, relay_maker: Maker
) -> None:
    org: Org = await make_org(client)
    bad, fine = await emit(test_db, org), await emit(test_db, org)
    await set_aside(relay_maker, bad)
    assert await state(test_db, bad) == (True, "ValueError: integration event has no brand")

    url = f"/admin/v1/events/{bad}/redeliver"
    assert (await client.post(url, json={}, headers=admin_auth(ADMIN))).status_code == 422
    again = await client.post(url, json={"reason": "Handler fixed"}, headers=admin_auth(ADMIN))
    assert again.status_code == 200, again.text
    assert again.json()["pending"] == 1
    assert str(bad) not in {r["id"] for r in again.json()["set_aside"]}
    assert await state(test_db, bad) == (False, None)

    async with test_db.owner_engine.connect() as conn:
        logged = (
            await conn.execute(
                select(AuditEvent.actor_type, AuditEvent.data)
                .where(
                    AuditEvent.organization_id == org.org_id,
                    AuditEvent.action == "outbox.event_redelivered",
                    AuditEvent.entity_id == bad,
                )
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert len(logged) == 1
    assert logged[0].actor_type == "platform"
    assert logged[0].data["reason"] == "Handler fixed"
    assert logged[0].data["relay_error"] == "ValueError: integration event has no brand"

    # Pending or delivered events are not the operator's to send again.
    twice = await client.post(url, json={"reason": "Once more"}, headers=admin_auth(ADMIN))
    assert (twice.status_code, twice.json()["code"]) == (409, "not_set_aside")
    delivered = await client.post(
        f"/admin/v1/events/{fine}/redeliver",
        json={"reason": "Not needed"},
        headers=admin_auth(ADMIN),
    )
    assert (delivered.status_code, delivered.json()["code"]) == (409, "not_set_aside")
    assert await state(test_db, fine) == (True, None)
    unknown = await client.post(
        f"/admin/v1/events/{uuid7()}/redeliver",
        json={"reason": "Unknown"},
        headers=admin_auth(ADMIN),
    )
    assert unknown.status_code == 404

    # The relay delivers it on its next pass.
    seen: list[UUID] = []

    async def deliver(event: OutboxEvent) -> None:
        seen.append(event.id)

    await relay_batch(relay_maker, deliver, limit=1000)
    assert bad in seen
    assert await state(test_db, bad) == (True, None)


async def test_the_platform_role_can_only_return_a_set_aside_event_to_pending(
    client: AsyncClient, test_db: DbHandles, relay_maker: Maker, platform_maker: Maker
) -> None:
    org: Org = await make_org(client)
    bad, fine = await emit(test_db, org), await emit(test_db, org)
    await set_aside(relay_maker, bad)
    refusals = [
        ("UPDATE outbox_event SET data = '{}' WHERE id = :e", bad, "permission denied"),
        ("DELETE FROM outbox_event WHERE id = :e", bad, "permission denied"),
        (
            "UPDATE outbox_event SET relay_error = 'another' WHERE id = :e",
            bad,
            'row-level security policy "platform_redeliver"',
        ),
        (
            "UPDATE outbox_event SET relay_error = NULL WHERE id = :e",
            bad,
            'row-level security policy "platform_redeliver"',
        ),
    ]
    for sql, event_id, why in refusals:
        async with platform_maker() as session:
            with pytest.raises(DBAPIError) as refused:
                async with session.begin():
                    await set_tenant(session, org.org_id, None)
                    await session.execute(text(sql), {"e": event_id})
            assert why in str(refused.value.orig), sql
    # A delivered event is out of its reach: the statement finds no row to change.
    async with platform_maker() as session, session.begin():
        await set_tenant(session, org.org_id, None)
        result = await session.execute(
            update(OutboxEvent).where(OutboxEvent.id == fine).values(relayed_at=None)
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
    assert await state(test_db, fine) == (True, None)
    # And without the organization's scope it changes nothing, set aside or not.
    async with platform_maker() as session, session.begin():
        result = await session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == bad)
            .values(relayed_at=None, relay_error=None)
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
        assert (await session.scalar(select(func.count()).select_from(OutboxEvent)) or 0) > 0
    assert (await state(test_db, bad))[1] is not None
