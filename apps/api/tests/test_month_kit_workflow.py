"""The month kit workflow (backlog 3.4.4): the relay starts it when a person asks to plan a
month; it runs the kit's idea request, the CMO strategist and the kit's monthly plan as child
workflows, and leaves everything waiting for one approval."""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import MonthKitReport, MonthKitRunRequest
from mos.orchestration.workflows import MonthKitWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.planning import month_kits as svc
from mos.planning.models import MonthKit
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_month_kits import Team, ask, finding, shown, use_strategist
from tests.test_monthly_plan_workflow import settings, temporal_client, workers
from tests.test_monthly_plans import Desk, desk
from tests.test_outbox_relay import drain

pytestmark = pytest.mark.integration
__all__ = ["settings", "temporal_client"]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def relayed(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    d: Desk,
    kit_id: str,
    provider: Team,
) -> MonthKitReport:
    request = MonthKitRunRequest(org_id=d.org, kit_id=UUID(kit_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)  # type: ignore[arg-type]
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                MonthKitWorkflow.run, request.workflow_id
            )
            report: MonthKitReport = await asyncio.wait_for(handle.result(), timeout=180)
    finally:
        await redis.delete(stream_key(d.org))
        await redis.aclose()
    return report


@pytest.mark.temporal
async def test_the_relay_starts_the_kit_and_everything_waits_for_one_approval(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_strategist(monkeypatch, active=True)
    await drain(relay_maker)
    d = await desk(client, test_db)
    await finding(d, "Monsoon treks")
    asked = await ask(d)
    provider = Team()
    report = await relayed(
        temporal_client, settings, test_db, s3_store, relay_maker, d, asked["id"], provider
    )

    assert (report.status, report.reason) == ("ready", None)
    assert provider.seen == ["OpportunityCandidates", "StrategyDraft", "MonthlyPlan", "BrandReview"]
    kit = await shown(d, asked["id"])
    assert {k: v["status"] for k, v in kit["steps"].items()} == {
        "ideas": "done",
        "strategy": "done",
        "calendar": "done",
    }
    assert (kit["ideas"]["status"], kit["strategy"]["status"], kit["plan"]["status"]) == (
        "answered",
        "in_review",
        "proposed",
    )
    assert await d.entries() == []
    async with tenant_session(d.system, test_db.app_maker) as session:
        row = await session.get(MonthKit, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        assert instance is not None
        assert (instance.definition_key, instance.state) == ("month_kit", "qa_review")
        assert instance.trigger_ref == f"month_kit:{asked['id']}"
        tasks = list(
            await session.scalars(select(Task).where(Task.workflow_instance_id == instance.id))
        )
        assert [(t.key, t.agent_key) for t in tasks] == [("strategy", "cmo.strategist@1")]

    approved = await d.t.made("owner", "POST", f"/month-kits/{asked['id']}/approve", {})
    assert approved["outcome"] == {
        "ideas_accepted": 1,
        "strategy_approved": True,
        "entries_created": 2,
    }
    assert len(await d.entries()) == 2


@pytest.mark.temporal
async def test_without_research_or_a_strategist_the_calendar_is_still_drafted(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_strategist(monkeypatch, active=False)
    await drain(relay_maker)
    d = await desk(client, test_db)
    asked = await ask(d)
    provider = Team()
    report = await relayed(
        temporal_client, settings, test_db, s3_store, relay_maker, d, asked["id"], provider
    )
    assert report.status == "ready"
    assert provider.seen == ["MonthlyPlan", "BrandReview"]
    kit = await shown(d, asked["id"])
    assert kit["steps"]["ideas"] == {"status": "skipped", "note": svc.NO_FINDINGS}
    assert kit["steps"]["strategy"] == {"status": "skipped", "note": svc.NO_STRATEGIST}
    assert kit["steps"]["calendar"]["status"] == "done"
