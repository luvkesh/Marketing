"""Questions for the research agent (backlog 3.1.5, part 2): a person asks, the workflow
runs the agent with its read tools, and each finding it proposes waits for a person to
accept (a finding in their name, naming the agent's run) or reject."""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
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
from mos.agents.contracts import ResearchFindings
from mos.agents.definition import AgentDefinition
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.orchestration import agent_tasks, research_question
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ResearchQuestionReport, ResearchQuestionRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ResearchQuestionWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import questions
from mos.research.models import ResearchQuestion
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_research import add_source, brand, reference

INPUT = re.compile(r'<input contract="research.request@1">\n(.*)\n</input>', re.S)


class Researcher:
    """Reads every listed source first, then proposes one finding per source: grade C for
    the first, D for the others."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        ids = [s["source_id"] for s in given["sources"]]
        if len(request.messages) == 1:
            self.inputs.append(given)
            calls = tuple(
                ToolCall(f"t{i}", "research_source_read", {"source_id": s})
                for i, s in enumerate(ids)
            )
            return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=calls)
        findings = [
            {
                "topic": f"Finding {n}",
                "summary": "Domestic air travel grew 11% year on year.",
                "evidence_grade": "C" if n == 0 else "D",
                "relevance": 80 - n,
                "citations": [{"source_id": s, "locator": "p. 4", "quote": "grew 11%"}],
            }
            for n, s in enumerate(ids)
        ]
        body = {
            "summary": "Demand is growing.",
            "findings": findings,
            "gaps": ["No competitor prices in the sources."],
            "confidence": "medium",
        }
        return done(json.dumps(body))


def researchers(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "research" / "d2.market_researcher.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_researcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the researcher active."""
    real = [d for d in registry.registry().versions() if d.id != questions.RESEARCHER]
    agents = registry.Registry(real + researchers())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def system(b: dict[str, str]) -> OrgContext:
    return OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)


async def ask(client: AsyncClient, b: dict[str, str], who: str | None = None, **body: Any) -> Any:
    body.setdefault("question", "How is domestic travel demand changing?")
    return await client.post(f"{b['base']}/questions", json=body, headers=auth(who or b["owner"]))


def services(provider: Researcher) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def research(
    test_db: DbHandles, b: dict[str, str], question_id: str, provider: Researcher
) -> str:
    """What the workflow does, step by step in one process: prepare, the agent's task,
    record. Returns the question's status."""
    ctx = system(b)
    request = ResearchQuestionRunRequest(org_id=UUID(b["org"]), question_id=UUID(question_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await research_question.prepare(session, ctx, request, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session, ctx, services(provider), step.task_id, final_attempt=True
        )
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await research_question.record(session, ctx, request, step.task_id)
    return step.status


# --- asking --------------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_question_is_asked_with_the_brand_s_recent_sources(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    assert (await ask(client, b)).json()["code"] == "no_sources"
    first = await add_source(client, b, reference())
    second = await add_source(client, b, reference(title="Airline capacity report"))

    asked = await ask(client, b, question="  How is   domestic demand changing? ")
    assert asked.status_code == 202, asked.text
    body = asked.json()
    assert (body["question"], body["status"], body["data_realm"]) == (
        "How is domestic demand changing?",
        "requested",
        "live",
    )
    assert body["source_ids"] == [second, first]
    assert (body["proposals"], body["gaps"], body["summary"]) == ([], [], None)
    async with tenant_session(system(b), test_db.app_maker) as session:
        event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.entity_id == UUID(body["id"]))
        )
    assert event is not None
    assert event.event_type == "research.question_asked"

    chosen = await ask(client, b, source_ids=[first, first])
    assert chosen.json()["source_ids"] == [first]
    other = await brand(client)
    elsewhere = await add_source(client, other, reference())
    unknown = await ask(client, b, source_ids=[elsewhere])
    assert (unknown.status_code, unknown.json()["code"]) == (422, "source_not_found")
    # Two are waiting; a third may wait, a fourth may not (each one costs a run).
    assert (await ask(client, b)).status_code == 202
    busy = await ask(client, b)
    assert (busy.status_code, busy.json()["code"]) == (409, "too_many_questions")

    listed = await client.get(f"{b['base']}/questions", headers=auth(b["owner"]))
    assert len(listed.json()) == 3
    assert (
        await client.get(f"{other['base']}/questions", headers=auth(other["owner"]))
    ).json() == []
    hidden = await client.get(
        f"{other['base']}/questions/{body['id']}", headers=auth(other["owner"])
    )
    assert hidden.status_code == 404


@pytest.mark.integration
async def test_viewers_read_questions_but_do_not_ask(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    await add_source(client, b, reference())
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    assert (await ask(client, b, viewer)).status_code == 403
    asked = (await ask(client, b)).json()
    read = await client.get(f"{b['base']}/questions/{asked['id']}", headers=auth(viewer))
    assert read.status_code == 200
    assert read.json()["id"] == asked["id"]


# --- the agent's answer and people's decisions --------------------------------------------


@pytest.mark.integration
async def test_without_an_active_researcher_the_question_fails_saying_so(
    client: AsyncClient,
    test_db: DbHandles,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = [d for d in registry.registry().versions() if d.id != questions.RESEARCHER]
    agents = registry.Registry(real + researchers(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    b = await brand(client)
    await add_source(client, b, reference())
    asked = (await ask(client, b)).json()
    assert await research(test_db, b, asked["id"], Researcher()) == "failed"
    shown = (
        await client.get(f"{b['base']}/questions/{asked['id']}", headers=auth(b["owner"]))
    ).json()
    assert (shown["status"], shown["reason"]) == ("failed", research_question.NO_RESEARCHER)
    assert shown["finished_at"] is not None
    async with tenant_session(system(b), test_db.app_maker) as session:
        row = await session.get(ResearchQuestion, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("research_question", "cancelled")


@pytest.mark.integration
@pytest.mark.usefixtures("active_researcher")
async def test_people_accept_or_reject_each_proposed_finding(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    first = await add_source(client, b, reference())
    second = await add_source(client, b, reference(title="Airline capacity report"))
    asked = (await ask(client, b, source_ids=[first, second])).json()
    provider = Researcher()
    assert await research(test_db, b, asked["id"], provider) == "answered"
    (given,) = provider.inputs
    assert [s["source_id"] for s in given["sources"]] == [first, second]
    assert given["question"] == asked["question"]
    # Only descriptions: the agent had to read the sources through its tool.
    assert "excerpt" not in given["sources"][0]

    base = f"{b['base']}/questions/{asked['id']}"
    answered = (await client.get(base, headers=auth(b["owner"]))).json()
    assert (answered["status"], answered["confidence"], answered["summary"]) == (
        "answered",
        "medium",
        "Demand is growing.",
    )
    assert answered["gaps"] == ["No competitor prices in the sources."]
    run = answered["agent_execution_id"]
    assert run is not None
    one, _ = answered["proposals"]
    assert (one["index"], one["status"], one["evidence_grade"], one["relevance"]) == (
        0,
        "pending",
        "C",
        80,
    )
    assert one["citations"] == [{"source_id": first, "locator": "p. 4", "quote": "grew 11%"}]
    assert one["issues"] == []

    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    refused = await client.post(f"{base}/proposals/0/accept", headers=auth(viewer))
    assert refused.status_code == 403

    accepted = await client.post(f"{base}/proposals/0/accept", headers=auth(b["owner"]))
    assert accepted.status_code == 200, accepted.text
    decided = accepted.json()["proposals"][0]
    assert (decided["status"], decided["decided_by"]) == ("accepted", str(owner_id))
    finding = (
        await client.get(f"{b['base']}/findings/{decided['finding_id']}", headers=auth(b["owner"]))
    ).json()
    assert (finding["topic"], finding["evidence_grade"], finding["relevance"]) == (
        "Finding 0",
        "C",
        "0.80",
    )
    # Recorded in the person's name, naming the agent run that proposed it.
    assert (finding["created_by_type"], finding["proposed_by_execution_id"]) == ("user", run)
    assert [s["source"]["id"] for s in finding["sources"]] == [first]
    assert finding["sources"][0]["quote"] == "grew 11%"
    again = await client.post(f"{base}/proposals/0/accept", headers=auth(b["owner"]))
    assert (again.status_code, again.json()["code"]) == (409, "already_decided")

    rejected = await client.post(
        f"{base}/proposals/1/reject", json={"note": "  Too weak  "}, headers=auth(b["owner"])
    )
    assert rejected.status_code == 200, rejected.text
    assert (rejected.json()["proposals"][1]["status"], rejected.json()["proposals"][1]["note"]) == (
        "rejected",
        "Too weak",
    )
    missing = await client.post(f"{base}/proposals/2/accept", headers=auth(b["owner"]))
    assert missing.status_code == 404
    findings = (await client.get(f"{b['base']}/findings", headers=auth(b["owner"]))).json()
    assert [f["id"] for f in findings] == [decided["finding_id"]]

    async with tenant_session(system(b), test_db.app_maker) as session:
        row = await session.get(ResearchQuestion, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == row.workflow_instance_id)
        )
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("research_question", "qa_review")
    assert task is not None
    assert (task.key, task.agent_key, task.state) == (
        "research",
        "d2.market_researcher@1",
        "qa_review",
    )


@pytest.mark.integration
@pytest.mark.usefixtures("active_researcher")
async def test_a_proposal_citing_an_unlisted_source_cannot_be_accepted(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """The agent's own checks refuse that already; the question keeps its own guard."""
    b = await brand(client)
    first = await add_source(client, b, reference())
    answered = (await ask(client, b)).json()
    assert await research(test_db, b, answered["id"], Researcher()) == "answered"
    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done_row = await session.get(ResearchQuestion, UUID(answered["id"]))
        assert done_row is not None
        assert done_row.agent_execution_id is not None
        other = ResearchQuestion(
            organization_id=done_row.organization_id, brand_id=done_row.brand_id,
            question="Another question", status="researching",
            requested_by=done_row.requested_by, source_ids=[uuid7()], gaps=[], proposals=[],
            data_realm="live",
        )  # fmt: skip
        session.add(other)
        await session.flush()
        output = ResearchFindings.model_validate(
            {
                "summary": "Demand is growing.",
                "findings": [
                    {
                        "topic": "Demand",
                        "summary": "Domestic air travel grew 11%.",
                        "evidence_grade": "C",
                        "relevance": 50,
                        "citations": [{"source_id": first}],
                    }
                ],
                "confidence": "low",
            }
        )
        row = await questions.record_answer(
            session, ctx, other.id, done_row.agent_execution_id, output, datetime.now(UTC)
        )
        assert row.proposals[0]["issues"] == [f"cites a source the question did not list: {first}"]
        with pytest.raises(ProblemError, match="already answered or failed"):
            await questions.record_answer(
                session, ctx, other.id, done_row.agent_execution_id, output, datetime.now(UTC)
            )
        other_id = other.id
    refused = await client.post(
        f"{b['base']}/questions/{other_id}/proposals/0/accept", headers=auth(b["owner"])
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "proposal_has_issues")


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
@pytest.mark.usefixtures("active_researcher")
async def test_the_relay_starts_the_research_and_the_answer_waits_for_people(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    b = await brand(client)
    source = await add_source(client, b, reference())
    asked = (await ask(client, b)).json()
    request = ResearchQuestionRunRequest(org_id=UUID(b["org"]), question_id=UUID(asked["id"]))
    provider = Researcher()
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(provider),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    agents = build_worker(temporal_client, settings, "agents", deps)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                ResearchQuestionWorkflow.run, request.workflow_id
            )
            report: ResearchQuestionReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(b["org"])))
        await redis.aclose()
    assert (report.status, report.reason) == ("answered", None)
    shown = (
        await client.get(f"{b['base']}/questions/{asked['id']}", headers=auth(b["owner"]))
    ).json()
    (proposal,) = shown["proposals"]
    assert proposal["citations"][0]["source_id"] == source
    assert proposal["status"] == "pending"
    assert (await client.get(f"{b['base']}/findings", headers=auth(b["owner"]))).json() == []
