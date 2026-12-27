"""The monthly plan workflow (backlog 3.4.3): the relay starts it when a person asks for a
month; the CMO monthly planner drafts, code checks every item and sends the draft back once
with the reasons, the Brand Guardian reviews, and the Action Gateway decides."""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client
from temporalio.worker import Worker

from mos.agents import registry
from mos.agents.models import AgentExecution
from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, monthly_plan
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import MonthlyPlanReport, MonthlyPlanRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import MonthlyPlanWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.planning import monthly as svc
from mos.planning.models import MonthlyPlan as PlanRow
from mos.plans import credits, price_list
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import admin_auth, make_client
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_monthly_plans import MONTH, NEXT, Desk, day, desk, planners
from tests.test_outbox_relay import drain

INPUT = re.compile(r'<input contract="cmo.monthly_plan_request@1">\n(.*)\n</input>', re.S)


class Scripted:
    """The planner answers each attempt from a script; the Brand Guardian gives a verdict."""

    name = "scripted"

    def __init__(
        self,
        *attempts: list[dict[str, Any]],
        verdict: str = "pass",
        summaries: tuple[str, ...] = (),
    ) -> None:
        self.attempts, self.verdict = list(attempts), verdict
        self.summaries = list(summaries)
        self.seen: list[str] = []
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        title = (request.output_schema or {}).get("title")
        self.seen.append(str(title))
        if title == "MonthlyPlan":
            match = INPUT.search(request.messages[0].text)
            assert match is not None
            self.inputs.append(json.loads(match[1]))
            items = self.attempts.pop(0)
            summary = (
                self.summaries.pop(0) if self.summaries else "A month of monsoon travel ideas."
            )
            return done(json.dumps({"summary": summary, "items": items}))
        assert title == "BrandReview", title
        return done(json.dumps({"verdict": self.verdict, "issues": [], "confidence": "high"}))


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def activate_planner(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the planner active and delegated ``calendar.plan_month``."""
    real = [d for d in registry.registry().versions() if d.id != svc.PLANNER]
    agents = registry.Registry(real + planners().versions())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
def active_planner(monkeypatch: pytest.MonkeyPatch) -> None:
    activate_planner(monkeypatch)


def item(d: Desk, key: str, n: int, **fields: Any) -> dict[str, Any]:
    out: dict[str, Any] = d.item(key, n, **fields).model_dump(mode="json")
    return out


def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    provider: Scripted,
) -> tuple[Worker, Worker]:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=AgentServices(gateway, LocalHashingEmbedder()),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    return (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "agents", deps),
    )


async def plan(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    d: Desk,
    plan_id: str,
    provider: Scripted,
) -> MonthlyPlanReport:
    request = MonthlyPlanRunRequest(org_id=d.org, plan_id=UUID(plan_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                MonthlyPlanWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )
    assert isinstance(report, MonthlyPlanReport)
    return report


async def run_of(test_db: DbHandles, d: Desk, plan_id: str) -> tuple[PlanRow, WorkflowInstance]:
    async with tenant_session(d.system, test_db.app_maker) as session:
        row = await session.get(PlanRow, UUID(plan_id))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        assert instance is not None
        return row, instance


async def tasks(test_db: DbHandles, d: Desk, instance_id: UUID) -> dict[str, Task]:
    async with tenant_session(d.system, test_db.app_maker) as session:
        rows = await session.scalars(select(Task).where(Task.workflow_instance_id == instance_id))
        return {t.key: t for t in rows}


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_the_relay_starts_the_plan_and_a_person_decides_at_l1(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    d = await desk(client, test_db)
    provider = Scripted([item(d, "guide", 5), item(d, "reel", 9, format="reel")])
    asked = await d.ask(entries_wanted=2, constraints=["No posts on Sundays"])
    request = MonthlyPlanRunRequest(org_id=d.org, plan_id=UUID(asked["id"]))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                MonthlyPlanWorkflow.run, request.workflow_id
            )
            report: MonthlyPlanReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(d.org))
        await redis.aclose()

    assert provider.seen == ["MonthlyPlan", "BrandReview"]
    assert (report.status, report.attempts) == ("proposed", 1)
    assert (
        report.reason == "The brand's autonomy level keeps monthly plans for a person to approve."
    )
    (sent,) = provider.inputs
    assert (sent["month"], sent["entries_wanted"], sent["feedback"]) == (
        MONTH.isoformat(),
        2,
        [],
    )
    assert sent["constraints"] == ["No posts on Sundays"]
    assert await d.entries() == []

    row, instance = await run_of(test_db, d, asked["id"])
    assert (instance.definition_key, instance.state) == ("monthly_plan", "qa_review")
    assert instance.trigger_ref == f"monthly_plan:{asked['id']}"
    found = await tasks(test_db, d, instance.id)
    assert set(found) == {"draft-1", "review-1"}
    assert found["draft-1"].agent_key == "cmo.monthly_planner@1"
    assert found["review-1"].agent_key == "d5.brand_guardian@1"
    assert found["review-1"].input is not None
    assert "Topic reel" in found["review-1"].input["content"]
    assert found["review-1"].input["channel"] == "content calendar"
    # The guardian's pass approves the planner's draft, as the guardian's own run.
    assert found["draft-1"].state == "approved"
    async with tenant_session(d.system, test_db.app_maker) as session:
        guardian = await session.scalar(
            select(AgentExecution).where(AgentExecution.task_id == found["review-1"].id)
        )
        moved = await session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.entity_id == found["draft-1"].id, AuditEvent.action == "task.transition"
            )
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        )
    assert guardian is not None
    assert moved is not None
    assert (moved.actor_type, moved.actor_id, moved.data["to"]) == (
        "agent",
        guardian.id,
        "approved",
    )
    assert row.planner_execution_id is not None

    # People take it from here, exactly as with any proposed plan.
    approved = await d.t.made("marketer", "POST", f"/monthly-plans/{asked['id']}/approve", {})
    assert approved["status"] == "applied"
    assert sorted(e["topic"] for e in await d.entries()) == ["Topic guide", "Topic reel"]


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_at_l5_the_planner_fixes_its_draft_and_the_plan_goes_on_the_calendar(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
) -> None:
    d = await desk(client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=2)
    provider = Scripted(
        [item(d, "guide", 5), item(d, "letter", 9, format="newsletter")],
        [item(d, "guide", 5), item(d, "reel", 9, format="reel")],
    )

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert provider.seen == ["MonthlyPlan", "MonthlyPlan", "BrandReview"]
    assert (report.status, report.attempts) == ("applied", 2)
    assert provider.inputs[1]["feedback"] == [
        "Item 'letter': instagram takes post, carousel, reel, story"
    ]
    row, instance = await run_of(test_db, d, asked["id"])
    assert instance.state == "qa_review"
    found = await tasks(test_db, d, instance.id)
    assert set(found) == {"draft-1", "draft-2", "review-2"}
    assert (found["draft-1"].state, found["draft-1"].state_reason) == (
        "revision_required",
        "Item 'letter': instagram takes post, carousel, reel, story",
    )
    assert found["draft-2"].state == "approved"
    made = await d.entries()
    assert sorted(e["topic"] for e in made) == ["Topic guide", "Topic reel"]
    assert {(e["created_by_type"], e["created_by_id"]) for e in made} == {
        ("agent", str(row.planner_execution_id))
    }


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_a_plan_with_numbers_its_input_did_not_show_goes_back_then_to_a_person(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
) -> None:
    # t5-02: invented results in the summary and a rationale never pass as a plan.
    d = await desk(client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=1)
    invented = item(
        d, "guide", 5, rationale="Posts like this brought 12,400 visits and 380 bookings."
    )
    forecast = "This plan will bring about 45,000 new visitors in the month."
    provider = Scripted([invented], [invented], summaries=(forecast, forecast))

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert provider.seen == ["MonthlyPlan", "MonthlyPlan"]
    assert report.status == "escalated"
    feedback = provider.inputs[1]["feedback"]
    assert any('"45,000"' in line and line.startswith("summary") for line in feedback)
    assert any('"12,400"' in line and "rationale" in line for line in feedback)
    assert await d.entries() == []


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_a_plan_that_still_breaks_the_rules_goes_to_a_person(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
) -> None:
    d = await desk(client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=2)
    late = item(d, "late", 3, day=day(3, NEXT))
    provider = Scripted([item(d, "guide", 5), late], [item(d, "guide", 5), late])

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert provider.seen == ["MonthlyPlan", "MonthlyPlan"]
    assert (report.status, report.attempts) == ("escalated", 2)
    assert report.reason == "1 of 2 items still breaks the calendar's rules after a retry."
    _, instance = await run_of(test_db, d, asked["id"])
    assert instance.state == "qa_review"
    found = await tasks(test_db, d, instance.id)
    assert set(found) == {"draft-1", "draft-2"}
    assert {t.state for t in found.values()} == {"revision_required"}
    assert await d.entries() == []


@pytest.mark.temporal
async def test_without_an_active_planner_the_plan_fails_and_says_why(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = [d for d in registry.registry().versions() if d.id != svc.PLANNER]
    agents = registry.Registry(real + planners(active=False).versions())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    d = await desk(client, test_db)
    asked = await d.ask(entries_wanted=2)
    provider = Scripted()

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert provider.seen == []
    assert (report.status, report.reason) == ("failed", monthly_plan.NO_PLANNER)
    _, instance = await run_of(test_db, d, asked["id"])
    assert (instance.state, instance.state_reason) == ("cancelled", monthly_plan.NO_PLANNER)
    assert await tasks(test_db, d, instance.id) == {}
    shown = await d.shown(asked["id"])
    assert (shown["status"], shown["reason"]) == ("failed", monthly_plan.NO_PLANNER)
    # The month is free again.
    assert (await d.ask(entries_wanted=1))["status"] == "requested"


# --- credits: one month plan is paid once, and not at all when it did not work -----------

CREDITS_ADMIN = "monthly-plan-credits"


@pytest.fixture
async def metered_client(
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    platform_maker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    async with platform_maker() as session, session.begin():
        await price_list.sync(session, admin=CREDITS_ADMIN)
    settings = Settings(environment="ci", platform_admin_subjects=(CREDITS_ADMIN,))
    async for c in make_client(
        test_db, store=s3_store, settings=settings, platform_maker=platform_maker
    ):
        yield c


async def metered_desk(client: AsyncClient, test_db: DbHandles) -> Desk:
    """A desk on pay as you go with a pack of 1,000 credits."""
    d = await desk(client, test_db)
    admin = admin_auth(CREDITS_ADMIN)
    r = await client.put(
        f"/admin/v1/tenants/{d.org}/plan",
        json={"plan_key": "payg_v1", "reason": "Paid for it"},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/admin/v1/tenants/{d.org}/credits",
        json={"credits": 1_000, "source": "pack", "key": "pack", "note": "A pack"},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    return d


async def credits_left(test_db: DbHandles, d: Desk) -> int:
    async with tenant_session(d.system, test_db.app_maker) as session:
        return (await credits.status(session, d.system)).balance


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_a_month_plan_with_a_retry_is_paid_once(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    metered_client: AsyncClient,
) -> None:
    d = await metered_desk(metered_client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=2)
    provider = Scripted(
        [item(d, "guide", 5), item(d, "letter", 9, format="newsletter")],
        [item(d, "guide", 5), item(d, "reel", 9, format="reel")],
    )

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert (report.status, report.attempts) == ("applied", 2)
    assert await credits_left(test_db, d) == 1_000 - 60  # a report, once


@pytest.mark.temporal
@pytest.mark.usefixtures("active_planner")
async def test_a_month_plan_that_did_not_work_costs_nothing(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    metered_client: AsyncClient,
) -> None:
    d = await metered_desk(metered_client, test_db)
    await d.level(5)
    asked = await d.ask(entries_wanted=1)
    late = item(d, "late", 3, day=day(3, NEXT))
    provider = Scripted([late], [late])

    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)

    assert (report.status, report.attempts) == ("escalated", 2)
    assert report.reason == "Its one item still breaks the calendar's rules after a retry."
    assert await credits_left(test_db, d) == 1_000
