"""The adaptation production workflow (backlog 4.2.2, part 4): the relay starts it when a
person asks for adaptations of approved master content; the social writer adapts every
format still to write, the QA checks run, the Brand Guardian reviews each adaptation that
passed them, failing formats go back to the writer with what failed, and passing
adaptations wait in QA for a person."""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative.models import AdaptationProduction, ChannelAdaptation
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.adaptation_production import NO_GUARDIAN, NO_WRITER
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import AdaptationProductionReport, AdaptationProductionRunRequest
from mos.orchestration.workflows import AdaptationProductionWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.doubles import CRITIC_PASS
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import approved_master, stored_image
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_content_production_workflow import workers
from tests.test_model_gateway import done
from tests.test_outbox_relay import drain
from tests.test_qa_reviews import prohibit

INPUT = re.compile(r'<input contract="([a-z_.]+@\d+)">\n(.*)\n</input>', re.S)
WRITER = "d4.social_writer"
GUARDIAN = "d5.brand_guardian"

pytestmark = pytest.mark.temporal


class Scripted:
    """The social writer answers each cycle from a script; the Brand Guardian gives
    verdicts; the content critic, after it, passes the work."""

    name = "scripted"

    def __init__(self, answers: list[dict[str, Any]], verdicts: list[dict[str, Any]]) -> None:
        self.answers, self.verdicts = list(answers), list(verdicts)
        self.seen: list[str] = []
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        contract, given = match[1], json.loads(match[2])
        self.seen.append(contract)
        self.inputs.append(given)
        if contract == "creative.adaptation_request@1":
            return done(json.dumps(self.answers.pop(0)))
        if contract == "qa.critic_request@1":
            return done(json.dumps(CRITIC_PASS))
        assert contract == "brand_guardian.request@1", contract
        return done(json.dumps(self.verdicts.pop(0)))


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


def adapted(channel: str, format: str, text: str) -> dict[str, Any]:
    return {
        "channel": channel,
        "format": format,
        "mode": "convert",
        "texts": [{"name": "text", "text": text}],
        "rationale": "Shorter for the feed.",
    }


def answer(*adaptations: dict[str, Any]) -> dict[str, Any]:
    return {"adaptations": list(adaptations), "confidence": "high"}


def verdict(kind: str) -> dict[str, Any]:
    return {"verdict": kind, "issues": [], "confidence": "high"}


def with_agents(monkeypatch: pytest.MonkeyPatch, *, writer: bool, guardian: bool = True) -> None:
    """The real definitions, with the social writer (and the guardian) active or draft."""
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.social_writer.v1.yaml"
    base = yaml.safe_load(source.read_text())
    social = AgentDefinition.model_validate({**base, "status": "active" if writer else "draft"})
    real = [
        d
        for d in registry.registry().versions()
        if d.id != WRITER and (guardian or d.id != GUARDIAN)
    ]
    agents = registry.Registry([*real, social])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


async def ask(t: Team, master: dict[str, Any], *targets: dict[str, Any]) -> str:
    body = {"master_content_id": master["id"], "targets": list(targets)}
    r = await t.call("marketer", "POST", "/adaptation-productions", body)
    assert r.status_code == 202, r.text
    production_id: str = r.json()["id"]
    return production_id


async def produce(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    t: Team,
    production_id: str,
    provider: Scripted,
) -> AdaptationProductionReport:
    request = AdaptationProductionRunRequest(org_id=UUID(t.org), production_id=UUID(production_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                AdaptationProductionWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )
    assert isinstance(report, AdaptationProductionReport)
    return report


async def state_of(
    test_db: DbHandles, t: Team, production_id: str
) -> tuple[AdaptationProduction, WorkflowInstance | None, dict[str, Task]]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        row = await s.get(AdaptationProduction, UUID(production_id))
        assert row is not None
        instance = (
            None
            if row.workflow_instance_id is None
            else await s.get(WorkflowInstance, row.workflow_instance_id)
        )
        if instance is None:
            return row, None, {}
        rows = await s.scalars(select(Task).where(Task.workflow_instance_id == instance.id))
        return row, instance, {task.key: task for task in rows}


async def test_the_relay_starts_it_and_a_failed_format_goes_back_to_the_writer(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_agents(monkeypatch, writer=True)
    await drain(relay_maker)
    master = await approved_master(t)
    photo = await stored_image(t, test_db, 1080, 1350)
    await prohibit(t, "cheapest")
    provider = Scripted(
        [
            answer(
                adapted("instagram", "post", "The cheapest hills"),
                adapted("x", "post", "Hills, two hours away"),
            ),
            answer(adapted("instagram", "post", "Cool hills, close by")),
        ],
        [verdict("pass"), verdict("pass")],
    )
    production_id = await ask(
        t,
        master,
        {"channel": "instagram", "format": "post", "asset_version_ids": [photo]},
        {"channel": "x", "format": "post"},
    )
    request = AdaptationProductionRunRequest(org_id=UUID(t.org), production_id=UUID(production_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                AdaptationProductionWorkflow.run, request.workflow_id
            )
            report = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    assert provider.seen == [
        "creative.adaptation_request@1",
        "brand_guardian.request@1",
        "qa.critic_request@1",
        "creative.adaptation_request@1",
        "brand_guardian.request@1",
        "qa.critic_request@1",
    ]
    assert (report.status, report.cycles, report.reason) == ("ready", 2, None)
    first, x_review, x_critique, second, insta_review, _ = provider.inputs
    assert x_critique["content"] == x_review["channel"]
    assert [(g["channel"], g["format"]) for g in first["targets"]] == [
        ("instagram", "post"),
        ("x", "post"),
    ]
    assert first["targets"][1]["fields"][0]["max_length"] == 280
    assert (first["master"]["headline"], first["revise"]) == (master["headline"], [])
    assert x_review["channel"] == "x post"
    assert [(g["channel"], g["format"]) for g in second["targets"]] == [("instagram", "post")]
    assert second["revise"][0]["texts"] == [
        {"name": "text", "text": "The cheapest hills", "items": None}
    ]
    assert second["revise"][0]["problems"][0].startswith('text: Prohibited term "cheapest"')
    assert insta_review["channel"] == "instagram post"

    row, instance, tasks = await state_of(test_db, t, production_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("adaptation_production", "qa_review")
    assert instance.trigger_ref == f"adaptation_production:{production_id}"
    by_key = {f"{x['channel']}/{x['format']}": x for x in row.targets}
    insta, x = by_key["instagram/post"], by_key["x/post"]
    assert sorted(tasks) == sorted(
        ["write-1", "write-2"]
        + [f"{step}-{a['adaptation_id']}" for a in (x, insta) for step in ("review", "critique")]
    )
    assert tasks["write-1"].state == "revision_required"
    assert (tasks["write-1"].state_reason or "").startswith(
        'instagram/post: text: Prohibited term "cheapest"'
    )
    assert tasks["write-2"].state == "approved"
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        made = await s.get(ChannelAdaptation, UUID(insta["adaptation_id"]))
        assert made is not None
        assert (made.status, made.version, made.asset_version_ids) == ("in_qa", 2, [UUID(photo)])
    # A person decides, never the workflow.
    for target in (insta, x):
        approved = await move_adaptation(t, "approver", {"id": target["adaptation_id"]}, "approved")
        assert approved.status_code == 200, approved.text


async def test_without_a_guardian_adaptations_wait_for_a_person(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_agents(monkeypatch, writer=True, guardian=False)
    master = await approved_master(t)
    provider = Scripted([answer(adapted("x", "post", "Hills, two hours away"))], [])
    production_id = await ask(t, master, {"channel": "x", "format": "post"})

    report = await produce(temporal_client, settings, test_db, s3_store, t, production_id, provider)

    assert (report.status, report.cycles, report.reason) == ("ready", 1, NO_GUARDIAN)
    row, instance, tasks = await state_of(test_db, t, production_id)
    assert instance is not None
    assert instance.state == "qa_review"
    assert (row.targets[0]["state"], row.targets[0]["note"]) == ("passed", NO_GUARDIAN)
    assert sorted(tasks) == ["write-1"]  # no review ran, so nobody approved the task


async def test_without_an_active_writer_it_fails_and_says_why(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_agents(monkeypatch, writer=False)
    master = await approved_master(t)
    production_id = await ask(t, master, {"channel": "x", "format": "post"})
    provider = Scripted([], [])

    report = await produce(temporal_client, settings, test_db, s3_store, t, production_id, provider)

    assert (report.status, report.reason) == ("failed", NO_WRITER)
    assert provider.seen == []
    _, instance, tasks = await state_of(test_db, t, production_id)
    assert instance is not None
    assert (instance.state, tasks) == ("cancelled", {})
