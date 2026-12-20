"""The EmailTestSend workflow: the relay starts it when a person asks for a test send; it
sends one copy to that person through the email connector on the connectors pool."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ChangeReport, EmailTestSendRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import EmailTestSendWorkflow
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_email_campaigns import MAIL, campaign, email_adaptation, twin
from tests.test_outbox_relay import drain
from tests.test_publications import connect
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


async def test_the_relay_starts_it_and_it_sends_one_copy(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    row = await campaign(t, await email_adaptation(t, test_db), account)
    await drain(relay_maker)
    r = await t.call(
        "marketer",
        "POST",
        f"/email-campaigns/{row['id']}/test-sends",
        {"idempotency_key": f"test-{uuid4()}"},
    )
    assert r.status_code == 202, r.text
    request = EmailTestSendRequest(org_id=UUID(t.org), test_id=UUID(r.json()["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS, mail=MAIL
    )
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                EmailTestSendWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.status, report.attempts) == ("sent", 1)
    finally:
        await redis.aclose()
    (sent,) = twin().sent(ref)
    assert sent.subject.startswith("[Test] ")
    listed = (await t.call("viewer", "GET", f"/email-campaigns/{row['id']}/test-sends")).json()
    assert [x["status"] for x in listed] == ["sent"]
