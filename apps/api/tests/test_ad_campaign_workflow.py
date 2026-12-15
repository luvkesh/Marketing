"""The AdCampaign workflow (backlog 7.4.2): the relay starts it when a person asks to launch
a campaign; it launches it once through the ad platform's connector on the connectors pool,
finding it in the ad account when the answer was lost. Delivering the event again makes
nothing more."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.ads import launch
from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import AdCampaignRequest, ChangeReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AdCampaignWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_launch import budget, drafted, launched, shown, twin
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain
from tests.test_publish_engine import TOKENS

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


async def test_the_relay_starts_it_and_a_lost_answer_is_found_not_made_again(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await budget(t, test_db)
    ref = f"ads-{uuid7()}:lost"
    _, c = await drafted(t, test_db, ref=ref)
    await drain(relay_maker)
    r = await launched(t, c)
    assert r.status_code == 200, r.text
    request = AdCampaignRequest(org_id=UUID(t.org), campaign_id=UUID(c["id"]), retry_scale=0.01)
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, connectors:
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == launch.REQUESTED,
                        OutboxEvent.entity_id == request.campaign_id,
                    )
                )
            assert event is not None
            # The relay's own start uses the default waits; this test starts it shorter,
            # under the id the relay uses for this launch.
            await temporal_client.start_workflow(
                AdCampaignWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=task_queue(settings, "orchestration"),
            )
            handle = temporal_client.get_workflow_handle_for(
                AdCampaignWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            # Made with the answer lost, then found in the ad account.
            assert (report.status, report.attempts) == ("active", 2)
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            await relay.deliver(event)
    finally:
        await redis.aclose()
    after = await shown(t, c)
    assert (after["status"], after["launch_attempts"]) == ("active", 1)
    assert twin().made(ref) == 1
