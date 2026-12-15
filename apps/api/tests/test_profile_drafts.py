"""Guideline proposals from the brand's own website (backlog 3.2.1, part 3): a person asks
for proposals from a finished site read, the ``ProfileDraft`` workflow runs the brand
profiler on the read's pages, and each proposal waits on the Guidelines page as an
AI-proposed section until a person confirms or rejects it."""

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
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.orchestration import agent_tasks, profile_draft
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import ProfileDraftReport, ProfileDraftRunRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ProfileDraftWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import profile_drafts
from mos.research.models import ResearchProfileDraft
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_research import brand
from tests.test_research_fetch import FakeWeb
from tests.test_research_site import ask as ask_site_read
from tests.test_research_site import brand_site, read_all

pytestmark = pytest.mark.integration

INPUT = re.compile(r'<input contract="brand_profile.request@1">\n(.*)\n</input>', re.S)
Brand = dict[str, str]


class Profiler:
    """Reads every page it was given first, then proposes what ``answer`` returns for the
    pages (by default: positioning from the home page, tone of voice with a year its quote
    lacks, and values)."""

    name = "scripted"

    def __init__(self, *, read: bool = True) -> None:
        self.inputs: list[dict[str, Any]] = []
        self.read = read

    def answer(self, pages: list[dict[str, Any]]) -> dict[str, Any]:
        home, about = pages[0]["source_id"], pages[1]["source_id"]
        return {
            "summary": "The site presents a travel brand for India.",
            "proposals": [
                {
                    "section": "positioning",
                    "text": "Example Travel: flights and holidays across India.",
                    "rationale": "The home page names the brand and what it sells.",
                    "citations": [{"source_id": home, "quote": "Example Travel"}],
                },
                {
                    "section": "tone_of_voice",
                    "text": "Warm and plain, as it has been since 1999.",
                    "rationale": "The about page speaks plainly.",
                    "citations": [{"source_id": about, "quote": "About us"}],
                },
                {
                    "section": "values",
                    "text": "Fair prices, said plainly.",
                    "rationale": "The about page says so.",
                    "citations": [{"source_id": about, "quote": "About us"}],
                },
            ],
            "gaps": ["The site shows no content examples."],
            "confidence": "medium",
        }

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        if len(request.messages) == 1:
            self.inputs.append(given)
            if self.read:
                calls = tuple(
                    ToolCall(f"t{i}", "research_source_read", {"source_id": p["source_id"]})
                    for i, p in enumerate(given["pages"])
                )
                return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=calls)
        return done(json.dumps(self.answer(given["pages"])))


def profilers(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "research" / "d2.brand_profiler.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_profiler(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the profiler active."""
    real = [d for d in registry.registry().versions() if d.id != profile_drafts.PROFILER]
    agents = registry.Registry(real + profilers())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def system(b: Brand) -> OrgContext:
    return OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)


def guidelines(b: Brand) -> str:
    return b["base"].removesuffix("/research") + "/guidelines"


async def ask(client: AsyncClient, b: Brand, site_read_id: str, who: str | None = None) -> Any:
    return await client.post(
        f"{b['base']}/profile-drafts",
        json={"site_read_id": site_read_id},
        headers=auth(who or b["owner"]),
    )


async def site_read(
    client: AsyncClient, test_db: DbHandles, store: S3ObjectStore, b: Brand, web: FakeWeb
) -> str:
    """A finished read of the brand's site (the five pages of ``brand_site``)."""
    asked = await ask_site_read(client, b)
    assert asked.status_code == 202, asked.text
    await read_all(test_db, store, web, b, asked.json()["id"])
    return str(asked.json()["id"])


def services(provider: Profiler, store: S3ObjectStore) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder(), store)


async def draft(
    test_db: DbHandles, store: S3ObjectStore, b: Brand, draft_id: str, provider: Profiler
) -> str:
    """What the workflow does, step by step in one process: prepare, the agent's task,
    record. Returns the request's status."""
    ctx = system(b)
    request = ProfileDraftRunRequest(org_id=UUID(b["org"]), draft_id=UUID(draft_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await profile_draft.prepare(session, ctx, request, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session, ctx, services(provider, store), step.task_id, final_attempt=True
        )
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await profile_draft.record(session, ctx, request, step.task_id)
    return step.status


async def shown(client: AsyncClient, b: Brand, draft_id: str) -> Any:
    got = await client.get(f"{b['base']}/profile-drafts/{draft_id}", headers=auth(b["owner"]))
    assert got.status_code == 200, got.text
    return got.json()


# --- asking ----------------------------------------------------------------------------------


async def test_proposals_are_asked_for_from_a_finished_read_with_pages(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    missing = await ask(client, b, str(uuid7()))
    assert missing.status_code == 404
    waiting = (await ask_site_read(client, b)).json()
    unfinished = await ask(client, b, waiting["id"])
    assert (unfinished.status_code, unfinished.json()["code"]) == (409, "site_read_not_finished")

    # A read whose only page could not be fetched has nothing to propose from.
    empty = FakeWeb()
    empty.site("example.test", robots=404)
    await read_all(test_db, s3_store, empty, b, waiting["id"])
    nothing = await ask(client, b, waiting["id"])
    assert (nothing.status_code, nothing.json()["code"]) == (422, "no_pages")

    read = await site_read(client, test_db, s3_store, b, brand_site())
    asked = await ask(client, b, read)
    assert asked.status_code == 202, asked.text
    body = asked.json()
    assert (body["site_read_id"], body["status"], body["proposals"], body["gaps"]) == (
        read,
        "requested",
        [],
        [],
    )
    assert body["requested_by"] == str(await user_id_of(client, b["owner"]))
    busy = await ask(client, b, read)
    assert (busy.status_code, busy.json()["code"]) == (409, "profile_draft_in_progress")

    async with tenant_session(system(b), test_db.app_maker) as session:
        event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.entity_id == UUID(body["id"]))
        )
    assert event is not None
    assert (event.event_type, event.data["pages"]) == (profile_drafts.REQUESTED, 5)

    listed = await client.get(f"{b['base']}/profile-drafts", headers=auth(b["owner"]))
    assert [d["id"] for d in listed.json()] == [body["id"]]
    other = await brand(client)
    hidden = await client.get(
        f"{other['base']}/profile-drafts/{body['id']}", headers=auth(other["owner"])
    )
    assert hidden.status_code == 404
    assert (await ask(client, other, read)).status_code == 404
    assert (
        await client.get(f"{other['base']}/profile-drafts", headers=auth(other["owner"]))
    ).json() == []


async def test_people_who_write_guidelines_ask_and_viewers_only_read(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    read = await site_read(client, test_db, s3_store, b, brand_site())
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    marketer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "marketer")
    assert (await ask(client, b, read, viewer)).status_code == 403
    asked = await ask(client, b, read, marketer)
    assert asked.status_code == 202, asked.text
    got = await client.get(f"{b['base']}/profile-drafts/{asked.json()['id']}", headers=auth(viewer))
    assert (got.status_code, got.json()["status"]) == (200, "requested")


# --- the agent's answer ----------------------------------------------------------------------


async def test_without_an_active_profiler_the_request_fails_saying_so(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = [d for d in registry.registry().versions() if d.id != profile_drafts.PROFILER]
    agents = registry.Registry(real + profilers(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    b = await brand(client)
    read = await site_read(client, test_db, s3_store, b, brand_site())
    asked = (await ask(client, b, read)).json()
    assert await draft(test_db, s3_store, b, asked["id"], Profiler()) == "failed"
    failed = await shown(client, b, asked["id"])
    assert (failed["status"], failed["reason"]) == ("failed", profile_draft.NO_PROFILER)
    assert failed["finished_at"] is not None
    async with tenant_session(system(b), test_db.app_maker) as session:
        row = await session.get(ResearchProfileDraft, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("profile_draft", "cancelled")
    # A failed request no longer blocks another.
    assert (await ask(client, b, read)).status_code == 202


@pytest.mark.usefixtures("active_profiler")
async def test_each_proposal_waits_on_the_guidelines_page_for_a_person(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    confirmed = await client.put(
        f"{guidelines(b)}/values",
        json={"content": {"text": "Honest prices."}},
        headers=auth(b["owner"]),
    )
    assert confirmed.status_code == 200, confirmed.text
    read = await site_read(client, test_db, s3_store, b, brand_site())
    asked = (await ask(client, b, read)).json()
    provider = Profiler()
    assert await draft(test_db, s3_store, b, asked["id"], provider) == "proposed"

    (given,) = provider.inputs
    assert given["domain"] == "example.test"
    assert [p["title"] for p in given["pages"]] == [
        "Example Travel",
        "About us",
        "Contact",
        "Flights",
        "Monsoon offers",
    ]
    assert given["sections"] == list(profile_drafts.SECTIONS)
    assert given["confirmed_sections"] == ["values"]
    home, about = given["pages"][0], given["pages"][1]

    answered = await shown(client, b, asked["id"])
    assert (answered["status"], answered["confidence"], answered["summary"]) == (
        "proposed",
        "medium",
        "The site presents a travel brand for India.",
    )
    assert answered["gaps"] == ["The site shows no content examples."]
    positioning, tone, values = answered["proposals"]
    assert (positioning["section"], positioning["warnings"]) == ("positioning", [])
    assert positioning["citations"] == [
        {
            "source_id": home["source_id"],
            "quote": "Example Travel",
            "title": "Example Travel",
            "url": "https://example.test/",
        }
    ]
    assert tone["warnings"] == ["It has a number that its quotes do not contain: 1999."]
    assert values["warnings"] == ["Accepting it replaces the confirmed section."]
    assert values["citations"][0]["source_id"] == about["source_id"]

    # They wait on the Guidelines page, in the agent run's name, citing the pages.
    overview = (await client.get(guidelines(b), headers=auth(b["owner"]))).json()
    assert [g["section"] for g in overview["confirmed"]] == ["values"]
    pending = {g["id"]: g for g in overview["pending_proposals"]}
    assert set(pending) == {p["guideline_id"] for p in answered["proposals"]}
    waiting = pending[positioning["guideline_id"]]
    assert (waiting["status"], waiting["created_by_type"], waiting["content"]) == (
        "ai_proposed",
        "agent",
        {"text": "Example Travel: flights and holidays across India."},
    )
    assert waiting["source_refs"] == [f"research_source:{home['source_id']}"]
    assert waiting["rationale"] == "The home page names the brand and what it sells."

    decided = await client.post(
        f"{guidelines(b)}/proposals/{positioning['guideline_id']}/decision",
        json={"accept": True},
        headers=auth(b["owner"]),
    )
    assert decided.status_code == 200, decided.text
    after = (await client.get(guidelines(b), headers=auth(b["owner"]))).json()
    assert sorted(g["section"] for g in after["confirmed"]) == ["positioning", "values"]
    assert len(after["pending_proposals"]) == 2

    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(ResearchProfileDraft, UUID(asked["id"]))
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == row.workflow_instance_id)
        )
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == UUID(asked["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
        proposed = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "guideline.proposed",
                AuditEvent.entity_id == UUID(positioning["guideline_id"]),
            )
        )
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("profile_draft", "qa_review")
    assert task is not None
    assert (task.key, task.agent_key) == ("draft", "d2.brand_profiler@1")
    assert [e.action for e in events] == [
        "research.profile_draft_requested",
        "research.profile_draft_started",
        "research.profile_draft_proposed",
    ]
    assert events[2].data["sections"] == ["positioning", "tone_of_voice", "values"]
    assert proposed is not None
    assert (proposed.actor_type, proposed.actor_id) == ("agent", row.agent_execution_id)


@pytest.mark.usefixtures("active_profiler")
async def test_an_answer_citing_pages_it_did_not_read_is_not_kept(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    read = await site_read(client, test_db, s3_store, b, brand_site())
    asked = (await ask(client, b, read)).json()
    assert await draft(test_db, s3_store, b, asked["id"], Profiler(read=False)) == "failed"
    failed = await shown(client, b, asked["id"])
    assert failed["reason"].startswith("The brand profiler could not answer.")
    assert failed["proposals"] == []
    overview = (await client.get(guidelines(b), headers=auth(b["owner"]))).json()
    assert overview["pending_proposals"] == []


async def test_the_database_keeps_a_request_consistent(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    read = await site_read(client, test_db, s3_store, b, brand_site())
    asked = (await ask(client, b, read)).json()
    ctx = system(b)
    owner_id = await user_id_of(client, b["owner"])
    with pytest.raises(IntegrityError):  # one open request per brand
        async with tenant_session(ctx, test_db.app_maker) as session:
            session.add(
                ResearchProfileDraft(
                    organization_id=UUID(b["org"]),
                    brand_id=UUID(b["brand"]),
                    site_read_id=UUID(read),
                    status="drafting",
                    requested_by=owner_id,
                    gaps=[],
                    proposals=[],
                )
            )
    for change in (
        "status = 'proposed'",  # proposals name the agent's run
        "status = 'failed'",  # a failure says why
        "status = 'done'",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(
                    text(f"UPDATE research_profile_draft SET {change} WHERE id = :id"),  # noqa: S608
                    {"id": asked["id"]},
                )
    with pytest.raises(DBAPIError):  # kept, never deleted
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text("DELETE FROM research_profile_draft WHERE id = :id"), {"id": asked["id"]}
            )


# --- the workflow ----------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
@pytest.mark.usefixtures("active_profiler")
async def test_the_relay_starts_the_draft_and_the_proposals_wait_for_people(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    b = await brand(client)
    read = await site_read(client, test_db, s3_store, b, brand_site())
    await drain(relay_maker)  # the site read's own event is not this test's
    asked = (await ask(client, b, read)).json()
    request = ProfileDraftRunRequest(org_id=UUID(b["org"]), draft_id=UUID(asked["id"]))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(Profiler(), s3_store),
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
                ProfileDraftWorkflow.run, request.workflow_id
            )
            report: ProfileDraftReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(b["org"])))
        await redis.aclose()
    assert (report.status, report.reason) == ("proposed", None)
    answered = await shown(client, b, asked["id"])
    assert [p["section"] for p in answered["proposals"]] == [
        "positioning",
        "tone_of_voice",
        "values",
    ]
    overview = (await client.get(guidelines(b), headers=auth(b["owner"]))).json()
    assert (overview["confirmed"], len(overview["pending_proposals"])) == ([], 3)
