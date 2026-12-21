"""The AI drafts a language version (backlog L.4): the guard on the translator's output, the
ask, and the workflow that turns its text into a version in its run's name, checked like any
other and approved by a person."""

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
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.agents.contracts import TranslationDraft, TranslationRequest
from mos.agents.definition import AgentDefinition
from mos.agents.validation import validate
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.languages import drafts
from mos.languages.models import TranslationRun
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.translation_draft import NO_TRANSLATOR
from mos.orchestration.types import TranslationDraftReport, TranslationDraftRequest
from mos.orchestration.workflows import TranslationDraftWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_content_production_workflow import workers
from tests.test_languages import ORIGINAL, set_languages
from tests.test_model_gateway import done
from tests.test_outbox_relay import drain
from tests.test_publications import approved_adaptation

INPUT = re.compile(r'<input contract="([a-z_.]+@\d+)">\n(.*)\n</input>', re.S)
TAMIL = "இந்த தீபாவளிக்கு Skyways உடன் 2,999 முதல் பறக்கவும்"


def request(**extra: Any) -> TranslationRequest:
    return TranslationRequest.model_validate(
        {
            "brand_name": "Skyways",
            "source_language": "en-IN",
            "language": "ta-IN",
            "content": "x post",
            "fields": [
                {"name": "text", "text": ORIGINAL["text"], "max_length": 40},
                {"name": "posts[0]", "text": "Book by 31 May"},
            ],
            "glossary": [{"term": "Skyways"}],
            **extra,
        }
    )


def codes(draft: dict[str, Any], given: TranslationRequest | None = None) -> list[str]:
    output = TranslationDraft.model_validate({"confidence": "high", **draft})
    issues = validate("creative.translation_draft@1", output, given or request())
    return sorted(i.code for i in issues if i.severity == "block")


def test_the_guard_wants_every_field_once_names_kept_and_no_new_price() -> None:
    good = {"fields": [{"name": "text", "text": TAMIL[:40]}, {"name": "posts[0]", "text": "31"}]}
    assert codes(good) == []
    assert codes({"fields": [{"name": "text", "text": "Skyways 2,999"}]}) == ["field_missing"]
    assert codes(
        {
            "fields": [
                {"name": "text", "text": "Skyways 2,999"},
                {"name": "text", "text": "Skyways"},
                {"name": "posts[0]", "text": "31"},
                {"name": "title", "text": "x"},
            ]
        }
    ) == ["duplicate_field", "unknown_field"]
    assert codes(
        {"fields": [{"name": "text", "text": "ஸ்கைவேஸ் 2,999"}, {"name": "posts[0]", "text": "31"}]}
    ) == ["term_changed"]
    assert codes(
        {
            "fields": [
                {"name": "text", "text": "Skyways " + "அ" * 60},
                {"name": "posts[0]", "text": "x"},
            ]
        }
    ) == ["over_limit"]
    # A price in another currency the original and the claims never state is blocked.
    assert codes(
        {
            "fields": [
                {"name": "text", "text": "Skyways AED 149"},
                {"name": "posts[0]", "text": "31"},
            ]
        }
    ) == ["unsupported_price"]
    claimed = request(
        claims=[{"claim_id": str(uuid7()), "text": "From AED 149 for UAE guests"}],
        market={"name": "Dubai", "country": "AE", "currency": "AED"},
    )
    priced = {
        "fields": [{"name": "text", "text": "Skyways AED 149"}, {"name": "posts[0]", "text": "31"}]
    }
    assert codes(priced, claimed) == []


def test_a_draft_takes_the_original_s_shape() -> None:
    original = {"text": "a", "posts": ["b", "c"], "media": 3}
    texts = {"text": "A", "posts[0]": "B", "posts[1]": "C"}
    assert drafts.copy_of(original, texts) == {"text": "A", "posts": ["B", "C"]}
    # A list with an item left out stays out, so the version's checks name it.
    assert drafts.copy_of(original, {"text": "A", "posts[0]": "B"}) == {"text": "A"}


class Scripted:
    """The translator answers from a script."""

    name = "scripted"

    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        assert match[1] == "creative.translation_request@1", match[1]
        self.inputs.append(json.loads(match[2]))
        return done(json.dumps(self.answers.pop(0)))


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def with_translator(monkeypatch: pytest.MonkeyPatch, *, active: bool) -> None:
    """The real definitions, with the translator active (as after a passing evaluation) or
    draft."""
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.translator.v1.yaml"
    base = yaml.safe_load(source.read_text())
    agent = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    real = [d for d in registry.registry().versions() if d.id != drafts.TRANSLATOR]
    agents = registry.Registry([*real, agent])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(drafts, "registry", lambda: agents)


@pytest.mark.integration
async def test_asking_needs_the_translator_on_and_one_ask_at_a_time(
    t: Team, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_translator(monkeypatch, active=False)
    await set_languages(t)
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    path = f"/adaptations/{a['id']}/translation-drafts"
    tamil = {"language": "ta-IN"}
    assert problem(await t.call("marketer", "POST", path, tamil)) == (
        409,
        "translator_unavailable",
    )
    assert (await t.call("viewer", "GET", path)).json() == {"ai_can_draft": False, "runs": []}
    with_translator(monkeypatch, active=True)
    assert problem(await t.call("viewer", "POST", path, tamil))[0] == 403
    assert problem(await t.call("marketer", "POST", path, {"language": "en-IN"})) == (
        422,
        "main_language",
    )
    first = await t.call("marketer", "POST", path, tamil)
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "requested"
    assert problem(await t.call("marketer", "POST", path, tamil)) == (409, "draft_in_progress")
    # Another language is its own ask.
    hindi = await t.call("marketer", "POST", path, {"language": "hi-IN"})
    assert hindi.status_code == 202, hindi.text
    listed = (await t.call("viewer", "GET", path)).json()
    assert listed["ai_can_draft"] is True
    assert [r["language"] for r in listed["runs"]] == ["hi-IN", "ta-IN"]


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def state_of(
    test_db: DbHandles, t: Team, run_id: str
) -> tuple[TranslationRun, WorkflowInstance | None]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        row = await s.get(TranslationRun, UUID(run_id))
        assert row is not None
        if row.workflow_instance_id is None:
            return row, None
        return row, await s.get(WorkflowInstance, row.workflow_instance_id)


@pytest.mark.temporal
async def test_the_relay_starts_it_and_the_draft_becomes_a_checked_version(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_translator(monkeypatch, active=True)
    await drain(relay_maker)
    await set_languages(t)
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    dubai = {"country": "AE", "region": "Dubai", "languages": ["ta-IN"], "currency": "AED"}
    gulf = await t.made("owner", "POST", "/markets", dubai)
    provider = Scripted(
        [
            {
                "fields": [{"name": "text", "text": TAMIL}],
                "notes": "The original has no price with a currency, so none was changed.",
                "confidence": "medium",
            }
        ]
    )
    path = f"/adaptations/{a['id']}/translation-drafts"
    asked = await t.call("marketer", "POST", path, {"language": "ta-IN", "market_id": gulf["id"]})
    assert asked.status_code == 202, asked.text
    run_id = asked.json()["id"]
    flow = TranslationDraftRequest(org_id=UUID(t.org), run_id=UUID(run_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                TranslationDraftWorkflow.run, flow.workflow_id
            )
            report = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    assert isinstance(report, TranslationDraftReport)
    assert (report.status, report.reason) == ("done", None)
    (given,) = provider.inputs
    assert (given["language"], given["source_language"]) == ("ta-IN", "en-IN")
    assert given["market"] == {"name": "Dubai", "country": "AE", "currency": "AED", "places": []}
    assert [f["name"] for f in given["fields"]] == ["text"]
    assert given["glossary"][0]["term"] == "Skyways"
    row, instance = await state_of(test_db, t, run_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("translation_draft", "qa_review")
    assert row.notes is not None
    assert row.notes.startswith("The original has no price")
    version = (await t.call("viewer", "GET", f"/translations/{row.result_translation_id}")).json()
    assert (version["author_user_id"], version["author_execution_id"]) == (
        None,
        str(row.agent_execution_id),
    )
    assert (version["market_id"], version["copy"]) == (gulf["id"], {"text": TAMIL})
    assert version["checks"]["passed"] is True, version["checks"]
    # The person who asked did not write it, so they may approve it like anyone else.
    decide = f"/translations/{version['id']}/decision"
    ok = await t.call("approver", "POST", decide, {"decision": "approve"})
    assert ok.status_code == 200, ok.text


@pytest.mark.temporal
async def test_without_an_active_translator_it_fails_and_writes_nothing(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_translator(monkeypatch, active=True)
    await set_languages(t)
    a = await approved_adaptation(t, test_db, copy=ORIGINAL)
    path = f"/adaptations/{a['id']}/translation-drafts"
    run_id = (await t.call("marketer", "POST", path, {"language": "ta-IN"})).json()["id"]
    with_translator(monkeypatch, active=False)  # switched off between the ask and the run
    provider = Scripted([])
    flow = TranslationDraftRequest(org_id=UUID(t.org), run_id=UUID(run_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                TranslationDraftWorkflow.run,
                flow,
                id=f"{flow.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )

    assert (report.status, report.reason) == ("failed", NO_TRANSLATOR)
    assert provider.inputs == []
    row, instance = await state_of(test_db, t, run_id)
    assert instance is not None
    assert (row.status, row.result_translation_id, instance.state) == (
        "failed",
        None,
        "cancelled",
    )
    assert (await t.call("viewer", "GET", f"/adaptations/{a['id']}/translations")).json() == []
