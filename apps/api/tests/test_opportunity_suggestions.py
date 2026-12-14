"""Opportunities suggested by the opportunity analyst (backlog 3.3.3, part 2): a person asks,
the workflow runs the agent with the brand's active findings, and each candidate waits for a
person to accept (an opportunity in their name, scored by code, naming the agent's run) or
reject."""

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
from mos.agents.contracts import OpportunityCandidates
from mos.agents.definition import AgentDefinition
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.opportunities import service as opportunities
from mos.opportunities import suggestions
from mos.opportunities.models import OpportunitySuggestion
from mos.orchestration import agent_tasks, opportunity_suggestion
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import OpportunitySuggestionReport, OpportunitySuggestionRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import OpportunitySuggestionWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_opportunities import Brand, brand
from tests.test_outbox_relay import drain

INPUT = re.compile(r'<input contract="opportunity.request@1">\n(.*)\n</input>', re.S)


class Analyst:
    """Reads the brand's findings first, then proposes one candidate per given finding (the
    first two at most), linking the first objective and segment it was given."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        if len(request.messages) == 1:
            self.inputs.append(given)
            call = ToolCall("t0", "research_findings_read", {})
            return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=(call,))
        objectives = [o["objective_id"] for o in given["objectives"][:1]]
        segments = [s["segment_id"] for s in given["segments"][:1]]
        candidates = [
            {
                "topic": f"Guide to {f['topic']}",
                "description": f"Content on {f['topic'].lower()}, as the finding shows.",
                "risks": ["Check the dates before publishing."],
                "finding_ids": [f["finding_id"]],
                "objective_ids": objectives,
                "segment_ids": segments,
            }
            for f in given["findings"][:2]
        ]
        body = {
            "summary": "Two opportunities from the findings.",
            "candidates": candidates,
            "gaps": ["No competitor content was recorded."],
            "confidence": "medium",
        }
        return done(json.dumps(body))


def analysts(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "content_strategy" / "d3.opportunity_analyst.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_analyst(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the analyst active."""
    real = [d for d in registry.registry().versions() if d.id != suggestions.ANALYST]
    agents = registry.Registry(real + analysts())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def system(b: Brand) -> OrgContext:
    return OrgContext(org_id=UUID(b.org), actor_type="system", actor_id=None)


async def ask(client: AsyncClient, b: Brand, who: str | None = None, **body: Any) -> Any:
    return await client.post(
        f"{b.base}/opportunity-suggestions", json=body, headers=auth(who or b.owner)
    )


def services(provider: Analyst) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def analyse(test_db: DbHandles, b: Brand, suggestion_id: str, provider: Analyst) -> str:
    """What the workflow does, step by step in one process: prepare, the agent's task,
    record. Returns the request's status."""
    ctx = system(b)
    request = OpportunitySuggestionRunRequest(org_id=UUID(b.org), suggestion_id=UUID(suggestion_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await opportunity_suggestion.prepare(session, ctx, request, f"test/{uuid7()}")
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
        step = await opportunity_suggestion.record(session, ctx, request, step.task_id)
    return step.status


async def finding(b: Brand, topic: str, relevance: str = "0.8") -> str:
    source = await b.post(
        "/research/sources",
        {
            "kind": "reference",
            "title": f"{topic} report",
            "publisher": "Example Research",
            "retrieved_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        },
    )
    made = await b.post(
        "/research/findings",
        {
            "topic": topic,
            "summary": f"Bookings for {topic.lower()} rose.",
            "relevance": relevance,
            "evidence_grade": "C",
            "sources": [{"source_id": source["id"]}],
        },
    )
    return str(made["id"])


# --- asking ----------------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_request_takes_the_brand_s_most_relevant_active_findings(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    empty = await ask(client, b)
    assert (empty.status_code, empty.json()["code"]) == (422, "no_findings")
    low = await finding(b, "Weekend trips", "0.4")
    high = await finding(b, "Hill stations", "0.9")
    archived = await finding(b, "Cruises", "0.95")
    await b.post(f"/research/findings/{archived}/archive", {"reason": "Out of date"}, 200)

    asked = await ask(client, b, focus="  the   monsoon ")
    assert asked.status_code == 202, asked.text
    body = asked.json()
    assert (body["focus"], body["status"], body["data_realm"]) == (
        "the monsoon",
        "requested",
        "live",
    )
    assert body["finding_ids"] == [high, low]
    assert (body["candidates"], body["gaps"], body["summary"]) == ([], [], None)
    async with tenant_session(system(b), test_db.app_maker) as session:
        event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.entity_id == UUID(body["id"]))
        )
    assert event is not None
    assert event.event_type == "opportunities.suggestions_requested"

    # One more may wait; a third may not (each one costs a run).
    assert (await ask(client, b)).json()["focus"] is None
    busy = await ask(client, b)
    assert (busy.status_code, busy.json()["code"]) == (409, "too_many_requests")
    too_long = await ask(client, b, focus="x" * 501)
    assert too_long.status_code == 422

    listed = await client.get(f"{b.base}/opportunity-suggestions", headers=auth(b.owner))
    assert [s["id"] for s in listed.json()][1] == body["id"]
    other = await brand(client)
    hidden = await client.get(
        f"{other.base}/opportunity-suggestions/{body['id']}", headers=auth(other.owner)
    )
    assert hidden.status_code == 404
    assert (
        await client.get(f"{other.base}/opportunity-suggestions", headers=auth(other.owner))
    ).json() == []


@pytest.mark.integration
async def test_viewers_read_suggestions_but_do_not_ask(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    await finding(b, "Hill stations")
    owner_id = await user_id_of(client, b.owner)
    viewer, _ = await add_member(test_db, UUID(b.org), owner_id, "viewer")
    assert (await ask(client, b, viewer)).status_code == 403
    asked = (await ask(client, b)).json()
    read = await client.get(f"{b.base}/opportunity-suggestions/{asked['id']}", headers=auth(viewer))
    assert (read.status_code, read.json()["id"]) == (200, asked["id"])


# --- the agent's answer and people's decisions -------------------------------------------


@pytest.mark.integration
async def test_without_an_active_analyst_the_request_fails_saying_so(
    client: AsyncClient,
    test_db: DbHandles,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = [d for d in registry.registry().versions() if d.id != suggestions.ANALYST]
    agents = registry.Registry(real + analysts(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    b = await brand(client)
    await finding(b, "Hill stations")
    asked = (await ask(client, b)).json()
    assert await analyse(test_db, b, asked["id"], Analyst()) == "failed"
    shown = (
        await client.get(f"{b.base}/opportunity-suggestions/{asked['id']}", headers=auth(b.owner))
    ).json()
    assert (shown["status"], shown["reason"]) == ("failed", opportunity_suggestion.NO_ANALYST)
    assert shown["finished_at"] is not None
    async with tenant_session(system(b), test_db.app_maker) as session:
        row = await session.get(OpportunitySuggestion, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("opportunity_suggestion", "cancelled")


@pytest.mark.integration
@pytest.mark.usefixtures("active_analyst")
async def test_people_accept_or_reject_each_candidate_and_code_scores_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    hills = await finding(b, "Hill stations", "0.9")
    weekends = await finding(b, "Weekend trips", "0.6")
    objective = await b.objective("Grow direct bookings")
    segment = await b.segment("Families")
    await b.post(
        "/opportunities",
        {"topic": "Guide to weekend trips", "finding_ids": [weekends]},
    )
    asked = (await ask(client, b, focus="Monsoon")).json()
    provider = Analyst()
    assert await analyse(test_db, b, asked["id"], provider) == "answered"
    (given,) = provider.inputs
    assert [f["finding_id"] for f in given["findings"]] == [hills, weekends]
    assert (given["findings"][0]["relevance"], given["focus"]) == (90, "Monsoon")
    assert given["objectives"] == [{"objective_id": objective, "name": "Grow direct bookings"}]
    assert given["segments"] == [{"segment_id": segment, "name": "Families"}]
    assert given["existing_topics"] == ["Guide to weekend trips"]

    base = f"{b.base}/opportunity-suggestions/{asked['id']}"
    answered = (await client.get(base, headers=auth(b.owner))).json()
    assert (answered["status"], answered["confidence"], answered["summary"]) == (
        "answered",
        "medium",
        "Two opportunities from the findings.",
    )
    assert answered["gaps"] == ["No competitor content was recorded."]
    run = answered["agent_execution_id"]
    assert run is not None
    one, two = answered["candidates"]
    assert (one["index"], one["topic"], one["status"]) == (0, "Guide to Hill stations", "pending")
    assert (one["finding_ids"], one["objective_ids"], one["audience_segment_ids"]) == (
        [hills],
        [objective],
        [segment],
    )
    assert (one["issues"], one["warnings"]) == ([], [])
    # The brand already has this topic: a person should look before accepting.
    assert two["warnings"] == ["The brand already has an opportunity with this topic."]

    owner_id = await user_id_of(client, b.owner)
    viewer, _ = await add_member(test_db, UUID(b.org), owner_id, "viewer")
    refused = await client.post(f"{base}/candidates/0/accept", headers=auth(viewer))
    assert refused.status_code == 403

    accepted = await client.post(f"{base}/candidates/0/accept", headers=auth(b.owner))
    assert accepted.status_code == 200, accepted.text
    decided = accepted.json()["candidates"][0]
    assert (decided["status"], decided["decided_by"]) == ("accepted", str(owner_id))
    made = (
        await client.get(
            f"{b.base}/opportunities/{decided['opportunity_id']}", headers=auth(b.owner)
        )
    ).json()
    # In the person's name, naming the agent run; scored by code from its links.
    assert (made["created_by_type"], made["proposed_by_execution_id"]) == ("user", run)
    assert (made["status"], made["finding_ids"], made["objective_ids"]) == (
        "new",
        [hills],
        [objective],
    )
    assert made["audience_segment_ids"] == [segment]
    assert made["risks"] == ["Check the dates before publishing."]
    assert made["score"]["methodology"].startswith("opportunity-score@")
    assert made["score"]["factors"]
    again = await client.post(f"{base}/candidates/0/accept", headers=auth(b.owner))
    assert (again.status_code, again.json()["code"]) == (409, "already_decided")

    rejected = await client.post(
        f"{base}/candidates/1/reject", json={"note": "  Already planned  "}, headers=auth(b.owner)
    )
    assert rejected.status_code == 200, rejected.text
    assert (
        rejected.json()["candidates"][1]["status"],
        rejected.json()["candidates"][1]["note"],
    ) == ("rejected", "Already planned")
    missing = await client.post(f"{base}/candidates/2/accept", headers=auth(b.owner))
    assert missing.status_code == 404
    listed = (await client.get(f"{b.base}/opportunities?status=all", headers=auth(b.owner))).json()
    assert sorted(o["topic"] for o in listed) == [
        "Guide to Hill stations",
        "Guide to weekend trips",
    ]

    async with tenant_session(system(b), test_db.app_maker) as session:
        row = await session.get(OpportunitySuggestion, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == row.workflow_instance_id)
        )
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("opportunity_suggestion", "qa_review")
    assert task is not None
    assert (task.key, task.agent_key, task.state) == (
        "analyse",
        "d3.opportunity_analyst@1",
        "qa_review",
    )


@pytest.mark.integration
@pytest.mark.usefixtures("active_analyst")
async def test_a_candidate_on_an_archived_finding_cannot_be_accepted(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """The agent's checks know only what it was given; the request keeps its own guard, and
    an agent's opportunity always needs a finding."""
    b = await brand(client)
    hills = await finding(b, "Hill stations")
    answered = (await ask(client, b)).json()
    assert await analyse(test_db, b, answered["id"], Analyst()) == "answered"
    await b.post(f"/research/findings/{hills}/archive", {"reason": "Superseded"}, 200)
    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as session:
        done_row = await session.get(OpportunitySuggestion, UUID(answered["id"]))
        assert done_row is not None
        assert done_row.agent_execution_id is not None
        other = OpportunitySuggestion(
            organization_id=done_row.organization_id, brand_id=done_row.brand_id,
            status="analysing", requested_by=done_row.requested_by, finding_ids=[UUID(hills)],
            gaps=[], candidates=[], data_realm="live",
        )  # fmt: skip
        session.add(other)
        await session.flush()
        output = OpportunityCandidates.model_validate(
            {
                "summary": "One opportunity.",
                "candidates": [
                    {"topic": "Hills", "description": "Hill stations.", "finding_ids": [hills]}
                ],
                "confidence": "low",
            }
        )
        row = await suggestions.record_answer(
            session, ctx, other.id, done_row.agent_execution_id, output, datetime.now(UTC)
        )
        assert row.candidates[0]["issues"] == [
            f"links a finding that is not active for the brand: {hills}"
        ]
        with pytest.raises(ProblemError, match="already answered or failed"):
            await suggestions.record_answer(
                session, ctx, other.id, done_row.agent_execution_id, output, datetime.now(UTC)
            )
        other_id = other.id
        # The opportunities service refuses an agent's opportunity without a finding.
        with pytest.raises(ProblemError, match="must link a finding") as refused_create:
            await opportunities.create(
                session, ctx, UUID(b.brand), topic="Hills", description=None, risks=[],
                links=opportunities.Links(), audience_fit=None, effort=None, risk_level=None,
                now=datetime.now(UTC), proposed_by_execution_id=done_row.agent_execution_id,
            )  # fmt: skip
        assert refused_create.value.code == "finding_required"
    refused = await client.post(
        f"{b.base}/opportunity-suggestions/{other_id}/candidates/0/accept", headers=auth(b.owner)
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "candidate_has_issues")
    # The first request's candidate rests on the finding archived since: the links are
    # checked again when a person accepts.
    stale = await client.post(
        f"{b.base}/opportunity-suggestions/{answered['id']}/candidates/0/accept",
        headers=auth(b.owner),
    )
    assert (stale.status_code, stale.json()["code"]) == (422, "finding_archived")


# --- the workflow ----------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
@pytest.mark.usefixtures("active_analyst")
async def test_the_relay_starts_the_analysis_and_the_candidates_wait_for_people(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    b = await brand(client)
    hills = await finding(b, "Hill stations")
    asked = (await ask(client, b)).json()
    request = OpportunitySuggestionRunRequest(org_id=UUID(b.org), suggestion_id=UUID(asked["id"]))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(Analyst()),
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
                OpportunitySuggestionWorkflow.run, request.workflow_id
            )
            report: OpportunitySuggestionReport = await asyncio.wait_for(
                handle.result(), timeout=120
            )
    finally:
        await redis.delete(stream_key(UUID(b.org)))
        await redis.aclose()
    assert (report.status, report.reason) == ("answered", None)
    shown = (
        await client.get(f"{b.base}/opportunity-suggestions/{asked['id']}", headers=auth(b.owner))
    ).json()
    (candidate,) = shown["candidates"]
    assert (candidate["finding_ids"], candidate["status"]) == ([hills], "pending")
    assert (await client.get(f"{b.base}/opportunities", headers=auth(b.owner))).json() == []
