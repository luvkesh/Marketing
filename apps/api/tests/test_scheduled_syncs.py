"""Scheduled syncs and stale alerts (backlog 2.6.7): what an account's next sync covers,
one alert per stale spell, and the integration events the relay acts on."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.measurement import service as measurement
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import connect, make_org, sync

pytestmark = pytest.mark.integration

TODAY = date(2026, 12, 13)
HOUR = timedelta(hours=1)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def system(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)


async def revoke(api: AsyncClient, org: Org, account: dict[str, Any]) -> None:
    r = await api.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/revoke",
        json={},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text


async def plan(test_db: DbHandles, org: Org, account: dict[str, Any]) -> Any:
    async with tenant_session(system(org), test_db.app_maker) as session:
        return await integrations.scheduled_sync(session, org.brand_id, UUID(account["id"]), TODAY)


async def events(test_db: DbHandles, org: Org, entity: UUID) -> list[str]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        rows = await session.scalars(
            select(OutboxEvent.event_type)
            .where(OutboxEvent.entity_id == entity)
            .order_by(OutboxEvent.id)
        )
        return list(rows.all())


async def test_the_next_sync_covers_the_latest_days_while_connected(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    account = await connect(client, org)
    connected = await plan(test_db, org, account)
    assert (connected.status, connected.active, connected.sync) == ("connected", True, True)
    assert connected.resources == ("daily_metrics",)
    assert connected.interval_hours == 6
    # Yesterday and the day before: complete days only.
    assert (connected.window.start, connected.window.end) == (
        date(2026, 12, 11),
        date(2026, 12, 12),
    )
    # A longer settlement window is read again, so revised numbers are picked up.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE data_source SET settlement_days = 3 WHERE id = :i"),
            {"i": account["data_source_id"]},
        )
    settling = await plan(test_db, org, account)
    assert (settling.window.start, settling.window.end) == (date(2026, 12, 9), date(2026, 12, 12))

    await revoke(client, org, account)
    revoked = await plan(test_db, org, account)
    assert (revoked.status, revoked.active, revoked.sync) == ("revoked", False, False)
    assert await events(test_db, org, UUID(account["id"])) == [
        "integration.connected",
        "integration.revoked",
    ]


async def test_an_expired_account_is_reviewed_but_not_synced(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    account = await connect(client, org, ":auth_expired")
    failed = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert failed.json()["code"] == "integration_expired"
    expired = await plan(test_db, org, account)
    assert (expired.status, expired.active, expired.sync) == ("expired", True, False)
    assert await events(test_db, org, UUID(account["id"])) == [
        "integration.connected",
        "integration.expired",
    ]


async def test_one_alert_per_stale_spell(
    client: AsyncClient,
    test_db: DbHandles,
    org: Org,
) -> None:
    account = await connect(client, org)
    source = UUID(account["data_source_id"])
    ctx = system(org)

    async def review(at: datetime) -> str | None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            return (await measurement.review_freshness(session, ctx, source, at)).alert

    async with tenant_session(ctx, test_db.app_maker) as session:
        created = (await measurement.get_source(session, org.brand_id, source)).created_at
    # Never synced: overdue once the 36-hour SLA has passed since the source was created.
    assert await review(created + 35 * HOUR) is None
    assert await review(created + 37 * HOUR) == "stale"
    assert await review(created + 40 * HOUR) is None  # one alert per spell
    synced = await sync(client, org, account, "2026-11-01", "2026-11-02")
    assert synced.status_code == 201
    now = datetime.now(UTC)
    assert await review(now) == "resolved"
    assert await review(now + HOUR) is None
    assert await review(now + 37 * HOUR) == "stale"
    assert await events(test_db, org, source) == [
        "measurement.source.stale",
        "measurement.source.resolved",
        "measurement.source.stale",
    ]
    # A revoked source is not expected to sync: no new alert, and the open one is resolved.
    await revoke(client, org, account)
    assert await review(now + 50 * HOUR) == "resolved"
    assert await review(now + 90 * HOUR) is None
