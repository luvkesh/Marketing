"""The SiteChange workflow (backlog 6.1.4): the relay starts it when a person asks to publish
an approved site change; it sends the change through the CMS connector on the connectors
pool, once. A change the public address does not show fails and is rolled back: the rollback
is queued as its own change, and its own run publishes it. Delivering an event again
changes nothing more."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ChangeReport, SiteChangeRequest
from mos.orchestration.workflows import SiteChangeWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain
from tests.test_publish_workflow import workers
from tests.test_site_changes import page_at
from tests.test_site_publishing import approved, queued, shown, site_at, wordpress

pytestmark = pytest.mark.temporal


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def test_the_relay_starts_it_and_a_change_that_does_not_verify_is_rolled_back(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    ref = f"wp-{uuid4().hex[:8]}:stale_public"
    site = await site_at(t, ref)
    about = await page_at(t, site, "/about")
    change = await approved(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    await drain(relay_maker)
    await queued(t, site, change)
    request = SiteChangeRequest(org_id=UUID(t.org), change_id=UUID(change["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                SiteChangeWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("failed", 1)
            # The rollback it queued starts its own run, which publishes it.
            async with relay_maker() as session:
                rollback_id = await session.scalar(
                    select(OutboxEvent.entity_id).where(
                        OutboxEvent.event_type == "website.change.queued",
                        OutboxEvent.entity_id != request.change_id,
                        OutboxEvent.organization_id == UUID(t.org),
                    )
                )
            assert rollback_id is not None
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            rolled = SiteChangeRequest(org_id=UUID(t.org), change_id=rollback_id)
            handle = temporal_client.get_workflow_handle_for(
                SiteChangeWorkflow.run, rolled.workflow_id
            )
            report = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("published", 1)
            # The first event delivered again finds the finished run: nothing more is sent.
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "website.change.queued",
                        OutboxEvent.entity_id == request.change_id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    assert (await shown(t, site, change["id"]))["status"] == "rolled_back"
    assert (await shown(t, site, str(rollback_id)))["status"] == "published"
    assert wordpress().sent(ref, change["id"]) == 1
    assert wordpress().sent(ref, str(rollback_id)) == 1
