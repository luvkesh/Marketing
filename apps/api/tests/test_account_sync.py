"""The AccountSync workflow (backlog 2.6.7) against the Temporal dev server: the relay starts
it when an account is connected, it syncs every interval, sends a stale alert for an account
that cannot sync, and ends when the account is revoked."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client, WorkflowExecutionStatus

from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.models import DataSource
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import AccountSyncReport, AccountSyncRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AccountSyncWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import connect, make_org
from tests.test_outbox_relay import drain

pytestmark = pytest.mark.temporal

Maker = async_sessionmaker[AsyncSession]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def workers(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> AsyncIterator[None]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        yield


async def source_of(test_db: DbHandles, org: Org, account: dict[str, Any]) -> DataSource:
    ctx = OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(DataSource, UUID(account["data_source_id"]))
        assert row is not None
        return row


async def eventually(check: Callable[[], Awaitable[bool]]) -> None:
    """Polls ``check`` (the database) for up to 30 seconds."""
    async with asyncio.timeout(30):
        while True:
            if await check():
                return
            await asyncio.sleep(0.2)


async def revoke(client: AsyncClient, org: Org, account: dict[str, Any]) -> None:
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations/{account['id']}/revoke",
        json={},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text


@pytest.mark.usefixtures("workers")
async def test_the_relay_starts_syncs_on_connect_and_a_revoke_ends_them(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    org: Org,
    relay_maker: Maker,
) -> None:
    await drain(relay_maker)
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    try:
        account = await connect(client, org)
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = AccountSyncRequest(
            org_id=org.org_id, brand_id=org.brand_id, account_id=UUID(account["id"])
        )
        handle = temporal_client.get_workflow_handle_for(
            AccountSyncWorkflow.run, request.workflow_id
        )

        async def synced() -> bool:
            return (await source_of(test_db, org, account)).last_synced_at is not None

        # The first round runs at once; the next is 6 hours away.
        await eventually(synced)
        assert (await handle.describe()).status == WorkflowExecutionStatus.RUNNING

        # Revoking is relayed as a signal, so the run ends now rather than in 6 hours.
        await revoke(client, org, account)
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        report: AccountSyncReport = await asyncio.wait_for(handle.result(), timeout=30)
        assert (report.ended, report.rounds, report.syncs_started) == ("revoked", 1, 1)
        assert report.syncs_failed == 0
    finally:
        await redis.delete(stream_key(org.org_id))
        await redis.aclose()


@pytest.mark.usefixtures("workers")
async def test_an_account_that_cannot_sync_raises_one_stale_alert(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    org: Org,
) -> None:
    account = await connect(client, org, ":auth_expired")
    request = AccountSyncRequest(
        org_id=org.org_id,
        brand_id=org.brand_id,
        account_id=UUID(account["id"]),
        interval_seconds=1,
        rounds_per_run=3,  # continues as new while the test runs
    )
    handle = await temporal_client.start_workflow(
        AccountSyncWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )
    source = await source_of(test_db, org, account)

    async def expired() -> bool:
        async with test_db.owner_engine.connect() as conn:
            status = await conn.scalar(
                text("SELECT status FROM integration_account WHERE id = :i"), {"i": account["id"]}
            )
            return bool(status == "expired")

    await eventually(expired)
    # 36 hours cannot pass in a test: only the database owner can move the source's birth.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE data_source SET created_at = created_at - interval '40 hours' WHERE id = :i"
            ),
            {"i": source.id},
        )

    async def alerted() -> bool:
        async with test_db.owner_engine.connect() as conn:
            found = await conn.scalars(
                select(OutboxEvent.event_type).where(OutboxEvent.entity_id == source.id)
            )
            return "measurement.source.stale" in found.all()

    await eventually(alerted)
    await asyncio.sleep(2.5)  # more rounds: still one alert for the spell
    await revoke(client, org, account)
    report: AccountSyncReport = await asyncio.wait_for(handle.result(), timeout=30)
    assert report.ended == "revoked"
    async with test_db.owner_engine.connect() as conn:
        found = await conn.scalars(
            select(OutboxEvent.event_type)
            .where(OutboxEvent.entity_id == source.id)
            .order_by(OutboxEvent.id)
        )
        assert found.all() == ["measurement.source.stale"]
    stored = await source_of(test_db, org, account)
    assert stored.last_synced_at is None
    assert stored.stale_alerted_at is not None
