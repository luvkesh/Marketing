"""The AssistantTurn workflow: the relay starts it for a posted message, the agents pool runs
the turn with the read tools, and the reply is recorded. A scripted model stands in."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.storage import S3ObjectStore
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import AssistantTurnReport, AssistantTurnRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AssistantTurnWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_assistant import Scripted, ask, services, team
from tests.test_outbox_relay import drain
from tests.test_research_questions import settings, temporal_client

__all__ = ["settings", "temporal_client"]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.temporal
async def test_the_relay_starts_the_turn_and_the_reply_is_recorded(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    t = await team(client, test_db)
    conversation, reply_id = await ask(t, "owner", "Is anything paused?", page="home")
    provider = Scripted(
        [("settings_read", {})],
        {
            "text": "Nothing is paused. You can see the switches on the Pause switches page.",
            "destination": {"key": "pauses"},
        },
    )
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(provider),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    request = AssistantTurnRunRequest(org_id=UUID(t.org), message_id=UUID(reply_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    agents = build_worker(temporal_client, settings, "agents", deps)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                AssistantTurnWorkflow.run, request.workflow_id
            )
            report: AssistantTurnReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert (report.message_id, report.status, report.reason) == (
        UUID(reply_id),
        "answered",
        None,
    )
    shown = await t.ok("owner", "GET", f"/conversations/{conversation}")
    reply = shown["messages"][-1]
    assert (reply["status"], reply["text"]) == (
        "answered",
        "Nothing is paused. You can see the switches on the Pause switches page.",
    )
    assert reply["destination"] == {
        "key": "pauses",
        "record_id": None,
        "path": "pauses",
        "prefill": None,
    }
    assert provider.inputs[0]["message"] == "Is anything paused?"
    assert '"paused": false' in provider.results[0]
