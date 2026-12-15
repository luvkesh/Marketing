"""The BudgetStop workflow (backlog 7.5.2): a spend read that reaches a hard budget
records it in the SpendCheck workflow; the relay then starts BudgetStop, which pauses the
campaign under it through the connectors pool. Delivering the event again asks for
nothing more."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import date, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.ads import budget_stops
from mos.ads.models import BudgetStop
from mos.connectors.sdk import SyncWindow
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import (
    BudgetStopRequest,
    CampaignPauseReport,
    SpendCheckReport,
    SpendCheckRequest,
)
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import BudgetStopWorkflow, SpendCheckWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system, twin
from tests.test_ad_outcomes import noon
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


async def test_a_spend_read_reaching_a_hard_budget_pauses_its_campaign_once(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A total budget: today's window holds the campaign's days.
    await budget(t, test_db, limit_minor=3_600_000)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    first = date.fromisoformat(c["first_day"])
    twin().discrepancy(account["account_ref"], c["platform_ref"], first, 4_000_000)
    day = first + timedelta(days=1)
    monkeypatch.setattr(twin(), "clock", lambda: noon(day))
    await drain(relay_maker)
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        done = await integrations.sync(
            session,
            system(t),
            s3_store,
            row,
            resource="campaign_spend",
            window=SyncWindow(first, first),
        )
    assert done.ingest is not None
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    checks = SpendCheckRequest(
        org_id=UUID(t.org),
        integration_account_id=UUID(account["id"]),
        sync_run_id=done.ingest.run.id,
    )
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            checked: SpendCheckReport = await asyncio.wait_for(
                temporal_client.get_workflow_handle_for(
                    SpendCheckWorkflow.run, checks.workflow_id
                ).result(),
                timeout=60,
            )
            assert checked.reached == 1
            async with tenant_session(system(t), test_db.app_maker) as session:
                stop = await session.scalar(select(BudgetStop))
            assert stop is not None
            assert stop.sync_run_id == done.ingest.run.id
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            request = BudgetStopRequest(org_id=UUID(t.org), stop_id=stop.id)
            handle = temporal_client.get_workflow_handle_for(
                BudgetStopWorkflow.run, request.workflow_id
            )
            report: CampaignPauseReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert (report.paused, report.failed, report.rounds) == (1, 0, 1)
            async with relay_maker() as session:
                event = await session.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == budget_stops.REACHED,
                        OutboxEvent.entity_id == stop.id,
                    )
                )
            assert event is not None
            await relay.deliver(event)
    finally:
        await redis.aclose()
    assert (await shown(t, c))["status"] == "paused"
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = await session.scalar(
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.action_type == "ads.pause")
        )
        settled = await session.get(BudgetStop, stop.id)
    assert asked == 1
    assert settled is not None
    assert (settled.paused, settled.failed) == (1, 0)
    assert settled.settled_at is not None
