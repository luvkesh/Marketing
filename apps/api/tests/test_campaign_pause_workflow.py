"""The CampaignPause workflow (backlog 7.8.1): the relay starts it when a pause that also
pauses the platform's campaigns is activated; it pauses every active campaign under it
through the connectors pool. Delivering the event again asks for nothing more."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import CampaignPauseReport, CampaignPauseRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import CampaignPauseWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system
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


async def test_the_relay_starts_it_and_it_pauses_each_campaign_once(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    running = []
    for _ in range(2):
        _, c = await drafted(t, test_db)
        assert (await launched(t, c)).status_code == 200
        assert await attempt(t, test_db, s3_store, c) == "active"
        running.append(c)
    await drain(relay_maker)
    r = await t.client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "brand", "brand_id": t.brand, "reason": "Card fraud alert"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 201, r.text
    pause_id = UUID(r.json()["id"])
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    request = CampaignPauseRequest(org_id=UUID(t.org), pause_id=pause_id)
    try:
        async with orchestration, connectors:
            # Activated without the option: the relay starts nothing.
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            r = await t.client.post(
                f"/api/v1/orgs/{t.org}/governance/pauses",
                json={
                    "scope_type": "brand",
                    "brand_id": t.brand,
                    "reason": "Card fraud alert",
                    "pause_platform": True,
                },
                headers=auth(t.subs["owner"]),
            )
            assert (r.status_code, r.json()["id"]) == (200, str(pause_id))
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                CampaignPauseWorkflow.run, request.workflow_id
            )
            report: CampaignPauseReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.paused, report.failed, report.rounds) == (2, 0, 1)
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "governance.pause.platform_requested",
                        OutboxEvent.entity_id == pause_id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    for c in running:
        assert (await shown(t, c))["status"] == "paused"
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = await session.scalar(
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.action_type == "ads.pause")
        )
    assert asked == 2
