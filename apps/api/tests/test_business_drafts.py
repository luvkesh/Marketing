"""Setup answers from the business profiler (owner's ask 2026-12-20): its contract and guard,
its eval set, and the ``BusinessDraft`` steps. After setup's read of the site is scanned, the
profiler writes the business's setup answers, goals and likely competitors; setup shows them
for the person to edit. Nothing is saved to the business profile here."""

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
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import evaluation, registry
from mos.agents.context import ContextItem, render
from mos.agents.contracts import (
    BusinessProfileProposal,
    BusinessProfileRequest,
    PageQuote,
    SitePage,
)
from mos.agents.definition import AgentDefinition
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.brand import service as brand_service
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage
from mos.orchestration import agent_tasks, business_draft
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import BusinessDraftRunRequest, ProfileDraftReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import BusinessDraftWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import brand_scan as scans
from mos.research import business_drafts
from mos.research.models import ResearchBusinessDraft
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_research import brand
from tests.test_research_fetch import FakeWeb
from tests.test_research_site import ask as ask_site_read
from tests.test_research_site import brand_site, read_all

PROFILER = business_drafts.PROFILER
HOME = UUID("01900000-0000-7000-8000-00000000e001")
ABOUT = UUID("01900000-0000-7000-8000-00000000e002")
UNREAD = UUID("01900000-0000-7000-8000-00000000e003")
ELSEWHERE = UUID("01900000-0000-7000-8000-00000000e099")

# What the page tool showed of each page read (as ``agent_context.tools`` renders it).
PAGE_TEXT = {
    HOME: "Book flights and hotels across India. Simple prices. Over 2,000 partner hotels.",
    ABOUT: "We started in Pune. Over 2,000 partner hotels. Help any time.",
}
SHOWN = (
    render(
        [
            ContextItem("research", "untrusted", "Page", t, f"source:{p}")
            for p, t in PAGE_TEXT.items()
        ]
    ),
)
INPUT = re.compile(r'<input contract="business_profile.request@1">\n(.*)\n</input>', re.S)
Brand = dict[str, str]


# --- contract, guard and eval set -------------------------------------------------------------


def request() -> BusinessProfileRequest:
    return BusinessProfileRequest.model_validate(
        {
            "brand_name": "Skyline Travel",
            "domain": "skyline.example",
            "pages": [
                SitePage(
                    source_id=page,
                    title=title,
                    url=f"https://skyline.example/{title.lower()}",
                    retrieved_at=datetime(2026, 12, 10, tzinfo=UTC),
                )
                for page, title in ((HOME, "Home"), (ABOUT, "About"), (UNREAD, "Careers"))
            ],
            "offered_countries": ["IN", "AE"],
        }
    )


def codes(output: BusinessProfileProposal) -> list[tuple[str, str, str]]:
    read = frozenset({f"source:{HOME}", f"source:{ABOUT}"})
    return [
        (i.code, i.severity, i.path)
        for i in validate("business_profile.proposal@1", output, request(), read=read, said=SHOWN)
    ]


def test_answers_cite_pages_it_read_once_and_name_offered_countries() -> None:
    output = BusinessProfileProposal.model_validate(
        {
            "summary": "A travel agency for India.",
            "business_category": "Online travel agency",
            "products_and_services_summary": "Flights and hotels from over 2,000 partners.",
            "countries": ["IN", "JP"],
            "unique_selling_propositions": ["No hidden fees", "98% happy customers"],
            "goals": ["More sales"],
            "citations": [
                PageQuote(source_id=HOME, quote="Over 2,000 partner hotels."),
                PageQuote(source_id=HOME, quote="over  2,000 partner hotels."),
                PageQuote(source_id=UNREAD, quote="We are hiring."),
                PageQuote(source_id=ELSEWHERE, quote="Text from another site."),
            ],
            "confidence": "medium",
        }
    )
    assert codes(output) == [
        ("duplicate_source", "block", "citations[1].source_id"),
        ("source_not_read", "block", "citations[2].source_id"),
        ("unknown_source", "block", "citations[3].source_id"),
        ("unknown_country", "block", "countries[1]"),
        # 2,000 is quoted; 98% is not.
        ("unsupported_number", "flag", "unique_selling_propositions[1]"),
    ]
    # t3-06: a quote that is not on the page is refused and backs no figure.
    invented = output.model_copy(
        update={
            "citations": [PageQuote(source_id=ABOUT, quote="98% happy customers.")],
            "countries": [],
            "unique_selling_propositions": ["98% happy customers"],
            "products_and_services_summary": None,
        }
    )
    assert codes(invented) == [
        ("quote_not_in_source", "block", "citations[0].quote"),
        ("unsupported_number", "flag", "unique_selling_propositions[0]"),
    ]
    uncited = output.model_copy(update={"citations": [], "countries": []})
    assert codes(uncited) == [
        ("uncited", "flag", "citations"),
        ("unsupported_number", "flag", "products_and_services_summary"),
        ("unsupported_number", "flag", "unique_selling_propositions[1]"),
    ]


def test_goals_come_from_setups_list() -> None:
    with pytest.raises(ValidationError):
        BusinessProfileProposal.model_validate(
            {"summary": "A shop.", "goals": ["Go viral"], "confidence": "low"}
        )


def test_the_definition_is_active_only_reads_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(PROFILER, 1)
    assert definition is not None
    assert definition.status == "active"
    assert definition.tools_allowed == ("research.source.read",)
    assert definition.actions_prohibited == ("*",)
    eval_set = evaluation.eval_sets()[PROFILER]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    for case in eval_set.cases:
        given = BusinessProfileRequest.model_validate(case.input)
        read = {s.when.get("source_id") for s in case.tools if s.tool == "research.source.read"}
        assert {str(p.source_id) for p in given.pages} <= read, case.id
        assert set(given.offered_countries) <= set(business_drafts.SETUP_COUNTRIES), case.id


# --- the workflow's steps ----------------------------------------------------------------------


class Profiler:
    """Reads every page it was given, then answers from the first two."""

    name = "scripted"

    def __init__(self, *, cite: UUID | None = None) -> None:
        self.inputs: list[dict[str, Any]] = []
        self.cite = cite

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        if len(request.messages) == 1:
            self.inputs.append(given)
            calls = tuple(
                ToolCall(f"t{i}", "research_source_read", {"source_id": p["source_id"]})
                for i, p in enumerate(given["pages"])
            )
            return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=calls)
        home = str(self.cite or given["pages"][0]["source_id"])
        answer = {
            "summary": "A travel brand for India.",
            "business_category": "Online travel agency",
            "industry": "Travel",
            "products_and_services_summary": "Flights and holidays across India.",
            "business_models": ["b2c"],
            "countries": ["IN"],
            "languages": ["English"],
            "sales_channels": ["Website"],
            "unique_selling_propositions": ["Help since 1999"],
            "goals": ["More sales", "Show up in Google search"],
            "competitors": [{"name": "MakeMyTrip", "domain": "makemytrip.com", "why": "Same"}],
            "citations": [{"source_id": home, "quote": "Example Travel"}],
            "gaps": ["No prices shown."],
            "confidence": "medium",
        }
        return done(json.dumps(answer))


def profilers(*, active: bool = True) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "research" / "d2.business_profiler.v1.yaml"
    base = yaml.safe_load(source.read_text())
    mine = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    return registry.Registry(
        [d for d in registry.registry().versions() if d.id != PROFILER] + [mine]
    )


@pytest.fixture
def active_profiler(monkeypatch: pytest.MonkeyPatch) -> None:
    agents = profilers()
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(business_drafts, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def system(b: Brand) -> OrgContext:
    return OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)


async def scanned(
    client: AsyncClient, test_db: DbHandles, store: S3ObjectStore, b: Brand, web: FakeWeb
) -> UUID:
    """A finished read of the brand's site, scanned. Returns the read's id."""
    asked = await ask_site_read(client, b)
    assert asked.status_code == 202, asked.text
    await read_all(test_db, store, web, b, asked.json()["id"])
    read_id = UUID(asked.json()["id"])
    made = await scans.scan(test_db.app_maker, store, web.fetcher(), UUID(b["org"]), read_id)
    assert made is not None
    return read_id


async def drafts_of(test_db: DbHandles, b: Brand) -> list[ResearchBusinessDraft]:
    async with tenant_session(system(b), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ResearchBusinessDraft)
            .where(ResearchBusinessDraft.brand_id == UUID(b["brand"]))
            .order_by(ResearchBusinessDraft.created_at)
        )
        return list(rows)


async def run(
    test_db: DbHandles, store: S3ObjectStore, b: Brand, draft_id: UUID, p: Profiler
) -> str:
    """What the workflow does, step by step in one process."""
    ctx = system(b)
    req = BusinessDraftRunRequest(org_id=UUID(b["org"]), draft_id=draft_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await business_draft.prepare(session, ctx, req, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    gateway = Gateway({"anthropic": p, "backup": p}, ROUTES, BACKUP_PRICES)
    services = AgentServices(gateway, LocalHashingEmbedder(), store)
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(session, ctx, services, step.task_id, final_attempt=True)
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await business_draft.record(session, ctx, req, step.task_id)
    return step.status


async def latest(client: AsyncClient, b: Brand) -> Any:
    got = await client.get(f"{b['base']}/business-drafts/latest", headers=auth(b["owner"]))
    assert got.status_code == 200, got.text
    return got.json()


@pytest.mark.integration
async def test_without_an_active_profiler_nothing_is_asked(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agents = profilers(active=False)
    monkeypatch.setattr(business_drafts, "registry", lambda: agents)
    b = await brand(client)
    await scanned(client, test_db, s3_store, b, brand_site())
    assert await drafts_of(test_db, b) == []
    assert await latest(client, b) is None


@pytest.mark.integration
@pytest.mark.usefixtures("active_profiler")
async def test_after_setups_scan_the_ai_team_writes_the_answers(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    read_id = await scanned(client, test_db, s3_store, b, brand_site())
    [row] = await drafts_of(test_db, b)
    assert (row.status, row.site_read_id) == ("requested", read_id)
    async with tenant_session(system(b), test_db.app_maker) as session:
        event = await session.scalar(select(OutboxEvent).where(OutboxEvent.entity_id == row.id))
    assert event is not None
    assert event.event_type == business_drafts.REQUESTED
    waiting = await latest(client, b)
    assert (waiting["status"], waiting["answers"]) == ("requested", None)

    profiler = Profiler()
    assert await run(test_db, s3_store, b, row.id, profiler) == "proposed"
    given = profiler.inputs[0]
    assert given["offered_countries"] == list(business_drafts.SETUP_COUNTRIES)
    assert given["tagline"]
    assert len(given["pages"]) == 5
    answers = (await latest(client, b))["answers"]
    assert answers["business_category"] == "Online travel agency"
    assert answers["goals"] == ["More sales", "Show up in Google search"]
    assert answers["competitors"][0]["name"] == "MakeMyTrip"
    assert answers["citations"][0]["title"] == "Example Travel"
    # 1999 is in no quote: the person is told to check it.
    assert answers["warnings"] == ["It has a number that its quotes do not contain: 1999."]

    async with tenant_session(system(b), test_db.app_maker) as session:
        kept = await session.get(ResearchBusinessDraft, row.id)
        assert kept is not None
        assert kept.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, kept.workflow_instance_id)
        assert instance is not None
        assert (instance.definition_key, instance.state) == ("business_draft", "qa_review")
        actions = await session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_id == row.id).order_by(AuditEvent.seq)
        )
        assert list(actions) == [
            "research.business_draft_requested",
            "research.business_draft_started",
            "research.business_draft_proposed",
        ]
        # Nothing was saved to the business profile.
        assert await brand_service.current_profile(session, UUID(b["brand"])) is None

    other = await brand(client)
    assert await latest(client, other) is None


@pytest.mark.integration
@pytest.mark.usefixtures("active_profiler")
async def test_an_answer_citing_a_page_it_did_not_read_is_not_kept(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await scanned(client, test_db, s3_store, b, brand_site())
    [row] = await drafts_of(test_db, b)
    assert await run(test_db, s3_store, b, row.id, Profiler(cite=ELSEWHERE)) == "failed"
    failed = await latest(client, b)
    assert failed["answers"] is None
    assert failed["reason"].startswith("The business profiler could not answer.")


@pytest.mark.integration
@pytest.mark.usefixtures("active_profiler")
async def test_a_business_that_answered_setup_is_not_asked_again(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    ctx = OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        content = {"business_category": "Travel agency"}
        await brand_service.save_profile(session, ctx, UUID(b["brand"]), content)
    await scanned(client, test_db, s3_store, b, brand_site())
    assert await drafts_of(test_db, b) == []


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
@pytest.mark.usefixtures("active_profiler")
async def test_the_relay_starts_the_draft_and_setup_gets_the_answers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    b = await brand(client)
    asked = await ask_site_read(client, b)
    await read_all(test_db, s3_store, brand_site(), b, asked.json()["id"])
    await drain(relay_maker)  # the site read's own events are not this test's
    web = brand_site()
    read_id = UUID(asked.json()["id"])
    await scans.scan(test_db.app_maker, s3_store, web.fetcher(), UUID(b["org"]), read_id)
    [row] = await drafts_of(test_db, b)
    request = BusinessDraftRunRequest(org_id=UUID(b["org"]), draft_id=row.id)
    gateway = Gateway({"anthropic": Profiler(), "backup": Profiler()}, ROUTES, BACKUP_PRICES)
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=AgentServices(gateway, LocalHashingEmbedder(), s3_store),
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
                BusinessDraftWorkflow.run, request.workflow_id
            )
            report: ProfileDraftReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(b["org"])))
        await redis.aclose()
    assert (report.status, report.reason) == ("proposed", None)
    answers = (await latest(client, b))["answers"]
    assert answers["business_category"] == "Online travel agency"
