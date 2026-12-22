"""Refine my prompt (owner's ask 2026-12-22): the prompt writer's contract and guard, its eval
set, the ``PromptRefinement`` steps and the routes. A person presses Refine on a text box; the
writer rewrites their words as an instruction for the AI; the text box offers it back."""

import json
import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import evaluation, registry
from mos.agents.contracts import PromptRequest, PromptRewrite
from mos.agents.definition import AgentDefinition
from mos.agents.runtime import CREDIT_ACTION, CREDIT_FREE
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import prompt_refinements
from mos.creative.models import PromptRefinement
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, prompt_refinement
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import PromptRefinementRunRequest
from mos.outbox.models import OutboxEvent
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

WRITER = prompt_refinements.WRITER
INPUT = re.compile(r'<input contract="prompt.request@1">\n(.*)\n</input>', re.S)


# --- contract, guard and eval set -------------------------------------------------------------


def request(**given: Any) -> PromptRequest:
    base: dict[str, Any] = {
        "brand_name": "Skyline Travel",
        "language": "en-IN",
        "purpose": "post",
        "text": "diwali sale 20% off goa hotels https://skyline.example/diwali",
        "links": ["https://skyline.example/goa"],
        "max_length": 200,
    }
    return PromptRequest.model_validate({**base, **given})


def codes(prompt: str, **given: Any) -> list[tuple[str, str]]:
    output = PromptRewrite(prompt=prompt, said="Made it clearer.", confidence="high")
    return [(i.code, i.detail) for i in validate("prompt.rewrite@1", output, request(**given))]


def test_the_instruction_fits_names_only_given_links_and_invents_no_figures() -> None:
    assert codes("A Diwali post: 20% off Goa hotels, see https://skyline.example/diwali.") == []
    assert codes("Goa hotels, more at https://skyline.example/goa/") == []
    assert codes("Goa hotels at https://elsewhere.example/x and 30% off, ₹999 a night") == [
        ("unknown_link", "https://elsewhere.example/x"),
        ("unsupported_figure", "30%"),
        ("unsupported_figure", "₹999"),
    ]
    assert codes("x" * 201) == [("too_long", "201 > 200")]


def test_the_definition_reads_nothing_is_free_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(WRITER, 1) or next(
        d for d in registry.registry().versions() if d.id == WRITER
    )
    # Draft until its live eval passes.
    assert definition.status == "draft"
    assert definition.tools_allowed == ()
    assert definition.actions_prohibited == ("*",)
    assert WRITER in CREDIT_FREE
    assert WRITER not in CREDIT_ACTION
    eval_set = evaluation.eval_sets()[WRITER]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    for case in eval_set.cases:
        PromptRequest.model_validate(case.input)


# --- the workflow's steps ----------------------------------------------------------------------


class Writer:
    """Rewrites the words as a fuller picture instruction."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        answer = {
            "prompt": f"A bright photo: {given['text']}, soft morning light, eye level.",
            "said": "Added the light and the camera angle.",
            "confidence": "high",
        }
        return done(json.dumps(answer))


def writers(*, active: bool = True) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.prompt_writer.v1.yaml"
    base = yaml.safe_load(source.read_text())
    mine = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    return registry.Registry([d for d in registry.registry().versions() if d.id != WRITER] + [mine])


@pytest.fixture
def active_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    agents = writers()
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(prompt_refinements, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def run(
    test_db: DbHandles, store: S3ObjectStore, t: Team, refinement_id: UUID, w: Writer
) -> str:
    """What the workflow does, step by step in one process."""
    ctx = system(t)
    req = PromptRefinementRunRequest(org_id=UUID(t.org), refinement_id=refinement_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await prompt_refinement.prepare(session, ctx, req, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    gateway = Gateway({"anthropic": w, "backup": w}, ROUTES, BACKUP_PRICES)
    services = AgentServices(gateway, LocalHashingEmbedder(), store)
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(session, ctx, services, step.task_id, final_attempt=True)
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await prompt_refinement.record(session, ctx, req, step.task_id)
    return step.status


ASK = {
    "purpose": "picture",
    "text": "masala chai on a rainy window",
    "links": ["https://cafe.example/menu", "https://cafe.example/menu", " "],
    "pictures": 2,
    "max_length": 1500,
}


@pytest.mark.integration
async def test_without_an_active_writer_nobody_can_ask(
    t: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = writers(active=False)
    monkeypatch.setattr(prompt_refinements, "registry", lambda: agents)
    state = await t.call("viewer", "GET", "/prompt-writer")
    assert state.json() == {"ready": False}
    assert problem(await t.call("marketer", "POST", "/prompt-refinements", ASK)) == (
        409,
        "writer_not_ready",
    )


@pytest.mark.integration
@pytest.mark.usefixtures("active_writer")
async def test_the_writer_rewrites_the_words_and_the_text_box_gets_them_back(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert (await t.call("viewer", "GET", "/prompt-writer")).json() == {"ready": True}
    assert problem(await t.call("viewer", "POST", "/prompt-refinements", ASK))[0] == 403
    blank = {**ASK, "text": "   "}
    assert problem(await t.call("marketer", "POST", "/prompt-refinements", blank)) == (
        422,
        "words_required",
    )
    asked = await t.call("marketer", "POST", "/prompt-refinements", ASK)
    assert asked.status_code == 202, asked.text
    assert (asked.json()["status"], asked.json()["prompt"]) == ("requested", None)
    refinement_id = UUID(asked.json()["id"])
    async with tenant_session(system(t), test_db.app_maker) as session:
        event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.entity_id == refinement_id)
        )
    assert event is not None
    assert event.event_type == prompt_refinements.REQUESTED

    writer = Writer()
    assert await run(test_db, s3_store, t, refinement_id, writer) == "done"
    given = writer.inputs[0]
    assert (given["purpose"], given["text"], given["pictures"]) == (
        "picture",
        "masala chai on a rainy window",
        2,
    )
    # Links once each, blanks dropped.
    assert given["links"] == ["https://cafe.example/menu"]
    assert given["max_length"] == 1500

    got = (await t.call("viewer", "GET", f"/prompt-refinements/{refinement_id}")).json()
    assert got["status"] == "done"
    assert got["prompt"].startswith("A bright photo: masala chai on a rainy window")
    assert got["said"] == "Added the light and the camera angle."

    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(PromptRefinement, refinement_id)
        assert row is not None
        assert row.words == ASK["text"]  # the person's words are kept as given
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        assert instance is not None
        assert (instance.definition_key, instance.state) == ("prompt_refinement", "qa_review")
        actions = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == refinement_id)
            .order_by(AuditEvent.seq)
        )
        assert list(actions) == [
            "creative.prompt_refinement_requested",
            "creative.prompt_refinement_started",
            "creative.prompt_refinement_done",
        ]

    # Running the workflow again changes nothing; another business cannot read it.
    assert await run(test_db, s3_store, t, refinement_id, writer) == "done"
    other = await team(t.client, test_db)
    seen = await other.call("owner", "GET", f"/prompt-refinements/{refinement_id}")
    assert seen.status_code == 404


@pytest.mark.integration
@pytest.mark.usefixtures("active_writer")
async def test_a_writer_that_cannot_answer_fails_so_people_can_press_refine_again(
    t: Team, test_db: DbHandles
) -> None:
    asked = await t.call("marketer", "POST", "/prompt-refinements", ASK)
    refinement_id = UUID(asked.json()["id"])
    ctx = system(t)
    req = PromptRefinementRunRequest(org_id=UUID(t.org), refinement_id=refinement_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await prompt_refinement.fail(session, ctx, req, "The workflow failed.")
    assert step.status == "failed"
    got = (await t.call("marketer", "GET", f"/prompt-refinements/{refinement_id}")).json()
    assert (got["status"], got["reason"], got["prompt"]) == ("failed", "The workflow failed.", None)
    assert (await t.call("marketer", "POST", "/prompt-refinements", ASK)).status_code == 202
