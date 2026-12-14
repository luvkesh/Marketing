"""The change workflow (backlog 5.3.3): the relay starts it when a person asks to edit or
delete a published post; it sends the change through the connector worker on the
connectors pool, once, and verified. Delivering the event again changes nothing more."""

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
from mos.orchestration.types import ChangeReport, PublicationChangeRequest
from mos.orchestration.workflows import PublicationChangeWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain
from tests.test_publication_changes import ask, published
from tests.test_publish_engine import scheduled, twin
from tests.test_publish_workflow import workers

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


async def test_the_relay_starts_it_and_it_deletes_the_post_once(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await published(t, test_db, s3_store, await scheduled(t, test_db, ref))
    await drain(relay_maker)
    queued = await t.made("marketer", "POST", f"/publications/{pub['id']}/changes", ask("delete"))
    request = PublicationChangeRequest(org_id=UUID(t.org), change_id=UUID(queued["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                PublicationChangeWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("done", 1)
            # The same event delivered again finds the finished run: nothing more is sent.
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "publishing.change.requested",
                        OutboxEvent.entity_id == request.change_id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    assert (await t.made("viewer", "GET", f"/publications/{pub['id']}", None))["status"] == (
        "deleted"
    )
    assert twin().posts(ref) == []
    assert twin().sent(ref, queued["id"]) == 1
