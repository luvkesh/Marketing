"""The AdDecision workflow (backlog 7.4.3): the relay starts it when a person decides to
pause or resume a running campaign; it runs it once through the connectors pool.
Delivering the event again changes nothing more."""

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.ads import decisions
from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import AdDecisionRequest, ChangeReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AdDecisionWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_decisions import decide, running
from tests.test_ad_launch import _account as row_of
from tests.test_ad_launch import budget, shown, twin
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


async def test_the_relay_starts_it_and_it_runs_the_decision_once(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    await drain(relay_maker)
    r = await decide(t, c)
    assert r.status_code == 201, r.text
    request = AdDecisionRequest(org_id=UUID(t.org), decision_id=UUID(r.json()["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                AdDecisionWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("executed", 1)
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == decisions.REQUESTED,
                        OutboxEvent.entity_id == request.decision_id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    assert (await shown(t, c))["status"] == "paused"
    listed = await twin().campaigns(await _account(t, test_db, account))
    assert [x.status for x in listed if x.ref == c["platform_ref"]] == ["paused"]


async def _account(t: Team, test_db: DbHandles, account: dict[str, Any]) -> Any:
    return integrations.account_for(await row_of(test_db, t, account))
