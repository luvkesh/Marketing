"""The EmailCampaign workflow (backlog 6.5.3): the relay starts it when a person asks to
send a campaign; it sends the campaign in batches through the email connector on the
connectors pool, one email per contact. Delivering the event again sends nothing more."""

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
from mos.email import sending
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ChangeReport, EmailCampaignRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import EmailCampaignWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_email_campaigns import MAIL, ask, campaign, contact, email_adaptation, shown, twin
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


async def test_the_relay_starts_it_and_it_sends_each_contact_one_email(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sending, "MAX_BATCH", 2)
    ref = f"news-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_email", ref)
    for name in ("asha", "ravi", "meera"):
        await contact(t, f"{name}@example.test")
    row = await campaign(t, await email_adaptation(t, test_db), account)
    await drain(relay_maker)
    r = await ask(t, row)
    assert r.status_code == 202, r.text
    request = EmailCampaignRequest(org_id=UUID(t.org), campaign_id=UUID(row["id"]))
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
                EmailCampaignWorkflow.run, request.workflow_id
            )
            report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
            # Two batches, then a round that finds no one pending.
            assert (report.status, report.attempts) == ("sent", 3)
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "email.campaign.queued",
                        OutboxEvent.entity_id == request.campaign_id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    done = await shown(t, row)
    assert (done["status"], done["batches"], done["counts"]["sent"]) == ("sent", 2, 3)
    sent = twin().sent(ref)
    assert len(sent) == 3
    assert all(twin().times_sent(ref, s.key) == 1 for s in sent)
