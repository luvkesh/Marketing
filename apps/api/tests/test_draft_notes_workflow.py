"""The draft notes workflow (backlog R.1.3): the relay starts it when a person asks the AI
to handle the notes on a draft; the note editor answers each note, code keeps its answers
as a new version sent for checks, and without an active editor the ask fails saying why."""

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
from mos.agents.definition import AgentDefinition
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import note_runs
from mos.creative.models import DraftNoteRun
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.draft_notes import NO_EDITOR
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import DraftNotesReport, DraftNotesRunRequest
from mos.orchestration.workflows import DraftNotesWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_content_production_workflow import workers
from tests.test_draft_notes import note, notes, suggest
from tests.test_master_content import approved_brief, written
from tests.test_model_gateway import done
from tests.test_outbox_relay import drain

INPUT = re.compile(r'<input contract="([a-z_.]+@\d+)">\n(.*)\n</input>', re.S)

pytestmark = pytest.mark.temporal


class Scripted:
    """The note editor answers from a script."""

    name = "scripted"

    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        assert match[1] == "creative.notes_request@1", match[1]
        self.inputs.append(json.loads(match[2]))
        return done(json.dumps(self.answers.pop(0)))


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


def with_editor(monkeypatch: pytest.MonkeyPatch, *, active: bool) -> None:
    """The real definitions, with the note editor active (as after a passing evaluation)
    or draft."""
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.note_editor.v1.yaml"
    base = yaml.safe_load(source.read_text())
    editor = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    real = [d for d in registry.registry().versions() if d.id != note_runs.EDITOR]
    agents = registry.Registry([*real, editor])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(note_runs, "registry", lambda: agents)


async def ask(t: Team, master: dict[str, Any]) -> str:
    body = {"subject_type": "master_content", "subject_id": master["id"]}
    r = await t.call("marketer", "POST", "/draft-notes/runs", body)
    assert r.status_code == 202, r.text
    run_id: str = r.json()["id"]
    return run_id


async def state_of(
    test_db: DbHandles, t: Team, run_id: str
) -> tuple[DraftNoteRun, WorkflowInstance | None]:
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        row = await s.get(DraftNoteRun, UUID(run_id))
        assert row is not None
        if row.workflow_instance_id is None:
            return row, None
        return row, await s.get(WorkflowInstance, row.workflow_instance_id)


async def test_the_relay_starts_it_and_the_editors_answers_become_a_version_in_checks(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_editor(monkeypatch, active=True)
    await drain(relay_maker)
    master = await written(t, await approved_brief(t))
    first = await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    which = (
        await note(t, "approver", master, field="body", kind="comment", body="Which five?")
    ).json()
    provider = Scripted(
        [
            {
                "answers": [
                    {"ref": "n1", "action": "accept"},
                    {"ref": "n2", "action": "reply", "reply": "I was not given their names."},
                ],
                "confidence": "high",
            }
        ]
    )
    run_id = await ask(t, master)
    request = DraftNotesRunRequest(org_id=UUID(t.org), run_id=UUID(run_id))
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                DraftNotesWorkflow.run, request.workflow_id
            )
            report = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()

    assert isinstance(report, DraftNotesReport)
    assert (report.status, report.reason) == ("done", None)
    (given,) = provider.inputs
    assert [(n["ref"], n["kind"], n["field"]) for n in given["notes"]] == [
        ("n1", "suggestion", "headline"),
        ("n2", "comment", "body"),
    ]
    row, instance = await state_of(test_db, t, run_id)
    assert instance is not None
    assert (instance.definition_key, instance.state) == ("draft_notes", "qa_review")
    assert instance.trigger_ref == f"draft_note_run:{run_id}"
    assert row.outcome == {first["id"]: "applied", which["id"]: "answered"}
    new = (await t.call("viewer", "GET", f"/master-content/{row.result_version_id}")).json()
    assert (new["version"], new["status"], new["author_type"]) == (2, "in_qa", "agent")
    assert new["headline"] == "Escape the heat in the hills"
    assert new["body"] == master["body"]
    listed = await notes(t, new)
    assert sorted(n["status"] for n in listed["notes"]) == ["answered", "applied"]


async def test_without_an_active_editor_it_fails_and_nothing_changes(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_editor(monkeypatch, active=True)
    master = await written(t, await approved_brief(t))
    await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    run_id = await ask(t, master)
    with_editor(monkeypatch, active=False)  # switched off between the ask and the run
    provider = Scripted([])
    request = DraftNotesRunRequest(org_id=UUID(t.org), run_id=UUID(run_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                DraftNotesWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )

    assert (report.status, report.reason) == ("failed", NO_EDITOR)
    assert provider.inputs == []
    row, instance = await state_of(test_db, t, run_id)
    assert instance is not None
    assert (row.status, row.result_version_id, instance.state) == ("failed", None, "cancelled")
    listed = await notes(t, master)
    assert [n["status"] for n in listed["notes"]] == ["open"]
    # A person can ask again once it is on.
    with_editor(monkeypatch, active=True)
    assert await ask(t, master) != run_id
