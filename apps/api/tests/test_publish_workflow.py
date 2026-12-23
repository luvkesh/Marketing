"""The publish workflow (backlog 5.3.2, 5.3.4): the relay starts it when a publication is
scheduled by API; it waits for the publication's time, publishes it through the connector
worker on the connectors pool, and retries an unknown outcome only after reading the
account. Delivering its events again, or running it again, never posts twice."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy
from temporalio.worker import Worker

from mos.connectors import registry
from mos.connectors.simulated.publishing import SimulatedPublisher
from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations.service import TokenConfig
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import PublishReport, PublishRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import PublishWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import ask_approval_for_posts, decide

pytestmark = pytest.mark.temporal

TOKENS = TokenConfig(Settings(environment="ci").execution_token_key, 300)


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


def workers(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> tuple[Worker, Worker]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    return (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    )


def instagram() -> SimulatedPublisher:
    return cast("SimulatedPublisher", registry.get("simulated_instagram"))


async def scheduled(t: Team, test_db: DbHandles, ref: str, seconds: float) -> dict[str, Any]:
    a = await approved_adaptation(t, test_db)
    account = await connect(t, "simulated_instagram", ref)
    body = {
        "adaptation_id": a["id"],
        "integration_account_id": account["id"],
        "scheduled_at": (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(),
        "idempotency_key": f"pub-{uuid4()}",
    }
    return await t.made("marketer", "POST", "/publications", body)


async def test_the_relay_starts_it_and_it_posts_once_at_its_time(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref, seconds=3)
    request = PublishRequest(org_id=UUID(t.org), publication_id=UUID(pub["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                PublishWorkflow.run, request.workflow_id
            )
            report: PublishReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("published", 1)
            published = await t.made("viewer", "GET", f"/publications/{pub['id']}", None)
            assert published["status"] == "published"
            assert datetime.fromisoformat(published["published_at"]) >= datetime.fromisoformat(
                pub["scheduled_at"]
            )

            # The event delivered again, and the workflow run again: still one post.
            again = await temporal_client.start_workflow(
                PublishWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=task_queue(settings, "orchestration"),
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
            rerun: PublishReport = await asyncio.wait_for(again.result(), timeout=60)
            assert (rerun.status, rerun.attempts) == ("published", 0)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert instagram().sent(ref, pub["id"]) == 1
    assert len(instagram().posts(ref, pub["id"])) == 1


async def test_an_unknown_outcome_is_reconciled_not_sent_again(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    ref = f"ig-{uuid4().hex[:8]}:unknown"
    pub = await scheduled(t, test_db, ref, seconds=1)
    request = PublishRequest(org_id=UUID(t.org), publication_id=UUID(pub["id"]), retry_scale=0.01)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    async with orchestration, connectors:
        report: PublishReport = await asyncio.wait_for(
            temporal_client.execute_workflow(
                PublishWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=60,
        )
    assert (report.status, report.attempts) == ("published", 2)
    assert instagram().sent(ref, pub["id"]) == 1
    assert len(instagram().posts(ref, pub["id"])) == 1


async def test_an_approval_decision_wakes_the_waiting_publication(
    t: Team,
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    # t4-17: the run waits up to approval_poll_seconds (5 minutes) between reads of an
    # approval; the decision's event signals it, so the post goes out at once.
    await ask_approval_for_posts(t, client)
    await drain(relay_maker)
    ref = f"ig-{uuid4().hex[:8]}"
    pub = await scheduled(t, test_db, ref, seconds=1)
    assert pub["status"] == "awaiting_approval"
    request = PublishRequest(org_id=UUID(t.org), publication_id=UUID(pub["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, connectors = workers(temporal_client, settings, test_db, s3_store)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            await asyncio.sleep(3)
            await decide(t, test_db, pub, "approve")
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                PublishWorkflow.run, request.workflow_id
            )
            report: PublishReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert report.status == "published"
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert instagram().sent(ref, pub["id"]) == 1
