"""The content production workflow (backlog 4.1.4, part 2): the relay starts it when a
person asks for a brief's master content; the copywriter writes, the QA checks run, the
Brand Guardian reviews, a failed cycle goes back to the copywriter with what failed, the
third escalates to a person, and a passing version waits in QA for a person."""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client
from temporalio.worker import Worker

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.agents.models import AgentExecution
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative.models import ContentProduction, MasterContent
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Provider, Route
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.content_production import NO_WRITER
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ContentProductionReport, ContentProductionRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ContentProductionWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.doubles import CRITIC_PASS
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_content_briefs import claim
from tests.test_master_content import approved_brief
from tests.test_master_content import move as move_master
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_qa_reviews import prohibit

INPUT = re.compile(r'<input contract="([a-z_.]+@\d+)">\n(.*)\n</input>', re.S)
WRITER = "d4.copywriter"

pytestmark = pytest.mark.temporal


class Scripted:
    """The copywriter answers each cycle from a script; the Brand Guardian gives verdicts;
    the content critic, after it, passes the work."""

    name = "scripted"

    def __init__(self, copies: list[dict[str, Any]], verdicts: list[dict[str, Any]]) -> None:
        self.copies, self.verdicts = list(copies), list(verdicts)
        self.seen: list[str] = []
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        contract, given = match[1], json.loads(match[2])
        self.seen.append(contract)
        self.inputs.append(given)
        if contract == "creative.copy_request@1":
            return done(json.dumps(self.copies.pop(0)))
        if contract == "qa.critic_request@1":
            return done(json.dumps(CRITIC_PASS))
        assert contract == "brand_guardian.request@1", contract
        return done(json.dumps(self.verdicts.pop(0)))


def copy(headline: str = "Beat the heat in the hills", **fields: Any) -> dict[str, Any]:
    return {
        "concept": "Cool hills, short hops",
        "headline": headline,
        "core_message": "Hill stations are a short flight away.",
        "body": "Five hill stations within two hours of a metro.",
        "claim_ids": [],
        "cta": "Plan your trip",
        "rationale": "Answers the brief's key message.",
        "confidence": "high",
        **fields,
    }


def verdict(kind: str, *issues: dict[str, str]) -> dict[str, Any]:
    return {"verdict": kind, "issues": list(issues), "confidence": "high"}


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


def with_writer(monkeypatch: pytest.MonkeyPatch, *, active: bool) -> None:
    """The real definitions, with the copywriter active or still a draft."""
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.copywriter.v1.yaml"
    base = yaml.safe_load(source.read_text())
    writer = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    real = [d for d in registry.registry().versions() if d.id != WRITER]
    agents = registry.Registry([*real, writer])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    provider: Provider,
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


async def produce(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    t: Team,
    production_id: str,
    provider: Scripted,
) -> ContentProductionReport:
    request = ContentProductionRunRequest(org_id=UUID(t.org), production_id=UUID(production_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                ContentProductionWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )
    assert isinstance(report, ContentProductionReport)
    return report


async def ask(t: Team, brief: dict[str, Any]) -> str:
    r = await t.call("marketer", "POST", "/content-productions", {"brief_id": brief["id"]})
    assert r.status_code == 202, r.text
    production_id: str = r.json()["id"]
    return production_id


async def state_of(
    test_db: DbHandles, t: Team, production_id: str
) -> tuple[ContentProduction, WorkflowInstance, dict[str, Task]]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        row = await s.get(ContentProduction, UUID(production_id))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await s.get(WorkflowInstance, row.workflow_instance_id)
        assert instance is not None
        rows = await s.scalars(select(Task).where(Task.workflow_instance_id == instance.id))
        return row, instance, {task.key: task for task in rows}


async def run_of(test_db: DbHandles, t: Team, task: Task) -> AgentExecution:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        found = await s.scalar(select(AgentExecution).where(AgentExecution.task_id == task.id))
        assert found is not None
        return found


async def version(test_db: DbHandles, t: Team, master_id: UUID | None) -> MasterContent:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        found = await s.get(MasterContent, master_id)
        assert found is not None
        return found


async def test_the_relay_starts_it_and_a_failed_check_goes_back_to_the_copywriter(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_writer(monkeypatch, active=True)
    await drain(relay_maker)
    offer = await claim(t, "Up to 20% off hill hotels", disclosure="T&Cs apply.")
    brief = await approved_brief(t, claim_ids=[offer])
    await prohibit(t, "cheapest")
    fixed = copy(body="Up to 20% off hill hotels. T&Cs apply.", claim_ids=[offer])
    provider = Scripted([copy("The cheapest hills"), fixed], [verdict("pass")])
    production_id = await ask(t, brief)
    request = ContentProductionRunRequest(org_id=UUID(t.org), production_id=UUID(production_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                ContentProductionWorkflow.run, request.workflow_id
            )
            report: ContentProductionReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    assert provider.seen == [
        "creative.copy_request@1",
        "creative.copy_request@1",
        "brand_guardian.request@1",
        "qa.critic_request@1",
    ]
    assert (report.status, report.cycles, report.reason) == ("ready", 2, None)
    first, second, review, critique = provider.inputs
    assert (critique["made_by"], critique["strictness"]) == ("ai_team", "strict")
    assert first["revise"] is None
    assert first["brief"]["key_messages"] == ["Book early"]
    assert first["claims"] == [
        {"claim_id": offer, "text": "Up to 20% off hill hotels Required disclosure: T&Cs apply."}
    ]
    assert second["revise"]["headline"] == "The cheapest hills"
    assert second["revise"]["problems"][0].startswith('headline: Prohibited term "cheapest"')
    assert "body: Up to 20% off hill hotels. T&Cs apply." in review["content"]

    row, instance, tasks = await state_of(test_db, t, production_id)
    assert (instance.definition_key, instance.state) == ("content_production", "qa_review")
    assert instance.trigger_ref == f"content_production:{production_id}"
    assert set(tasks) == {"write-1", "write-2", "review-2", "critique-2"}
    assert tasks["write-1"].state == "revision_required"
    assert (tasks["write-1"].state_reason or "").startswith("Revise: headline: Prohibited term")
    assert tasks["write-2"].state == "approved"
    writer = await run_of(test_db, t, tasks["write-2"])
    latest = await version(test_db, t, row.master_content_id)
    assert (latest.status, latest.author_type, latest.agent_execution_id) == (
        "in_qa",
        "agent",
        writer.id,
    )
    # A person decides, never the workflow.
    approved = await move_master(t, "approver", {"id": str(latest.id)}, "approved")
    assert approved.status_code == 200, approved.text


async def test_three_failed_reviews_go_to_a_person(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_writer(monkeypatch, active=True)
    brief = await approved_brief(t)
    issue = {
        "severity": "major",
        "rule": "Too vague",
        "excerpt": "Five hill stations",
        "suggestion": "Name them",
    }
    provider = Scripted([copy(f"Hills {n}") for n in range(3)], [verdict("revise", issue)] * 3)
    production_id = await ask(t, brief)

    report = await produce(temporal_client, settings, test_db, s3_store, t, production_id, provider)

    assert (report.status, report.cycles) == ("escalated", 3)
    assert report.reason is not None
    assert report.reason.startswith("3 versions failed their review. Last problems: body: Too")
    assert len(provider.seen) == 6
    assert provider.inputs[2]["revise"]["problems"] == [
        'body: Too vague ("Five hill stations"). Suggestion: Name them'
    ]
    row, instance, tasks = await state_of(test_db, t, production_id)
    assert instance.state == "qa_review"
    assert sorted(tasks) == ["review-1", "review-2", "review-3", "write-1", "write-2", "write-3"]
    assert [tasks[f"write-{n}"].state for n in (1, 2, 3)] == ["revision_required"] * 3
    assert (await version(test_db, t, row.master_content_id)).status == "in_qa"


async def test_without_an_active_copywriter_it_fails_and_says_why(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_writer(monkeypatch, active=False)
    brief = await approved_brief(t)
    production_id = await ask(t, brief)
    provider = Scripted([], [])

    report = await produce(temporal_client, settings, test_db, s3_store, t, production_id, provider)

    assert (report.status, report.reason) == ("failed", NO_WRITER)
    assert provider.seen == []
    _, instance, tasks = await state_of(test_db, t, production_id)
    assert (instance.state, tasks) == ("cancelled", {})
