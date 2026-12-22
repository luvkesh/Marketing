"""The AI director (owner 2026-12-22: "Hard to direct a complete scene"): its contract and
guard, its eval set, the ``VideoDirector`` steps and the video maker's "plan it for me". A
person gives the idea; the agent drafts the hook, the scenes and the ending inside the rules
worked out in code; the person adjusts the plan, and nothing is made until they press Make."""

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
from mos.agents.contracts import VideoDirectorPlan, VideoDirectorRequest
from mos.agents.definition import AgentDefinition
from mos.agents.runtime import CREDIT_ACTION, CREDIT_FREE
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import video_director, video_plan
from mos.creative.video_maker_models import VideoProject
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import video_director as steps
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import VideoDirectorRunRequest
from mos.outbox.models import OutboxEvent
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

DIRECTOR = video_director.DIRECTOR
INPUT = re.compile(r'<input contract="video_director.request@1">\n(.*)\n</input>', re.S)


# --- contract, guard and eval set -------------------------------------------------------------


def request(**changes: Any) -> VideoDirectorRequest:
    base: dict[str, Any] = {
        "brand_name": "Aurora Journeys",
        "title": "Christmas in Vienna",
        "idea": "Christmas in Europe feels like a fairy tale",
        "inception": "indirect",
        "idea_words": ["christmas", "europe", "feels", "fairy", "tale"],
        "pace": "slow",
        "target_seconds": 20,
        "hook_min": 2,
        "hook_max": 5,
        "min_shot": 3,
        "max_shot": 9,
        "words_per_second": 1.8,
        "max_words": 6,
        "max_scenes": 8,
    }
    return VideoDirectorRequest.model_validate({**base, **changes})


def plan(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "hook": {
            "kind": "curiosity",
            "on_screen": "Where does snow glow?",
            "visual": "Snow falling past warm windows at dusk, close",
            "seconds": 4,
        },
        "scenes": [
            {"visual": "Lanterns over a market square at night", "seconds": 6, "camera": "pan"},
            {"visual": "A child's breath in cold air by a carousel", "seconds": 3},
            {"visual": "A horse carriage on a quiet lit street", "seconds": 4, "camera": "orbit"},
        ],
        "ending": {"on_screen": "Plan your winter", "seconds": 3},
        "look": "minimal",
        "font": "elegant_serif",
        "why": "Light and quiet show the fairy tale without saying it.",
        "confidence": "medium",
    }
    return {**base, **changes}


def codes(
    output: dict[str, Any], given: VideoDirectorRequest | None = None
) -> list[tuple[str, str]]:
    parsed = VideoDirectorPlan.model_validate(output)
    issues = validate("video_director.plan@1", parsed, given or request())
    return [(i.code, i.path) for i in issues]


def test_a_plan_keeps_the_length_reading_and_idea_rules() -> None:
    assert codes(plan()) == []


@pytest.mark.parametrize("pace", ["slow", "comfortable", "fast"])
def test_the_plan_to_write_keeps_the_pace_and_never_passes_its_placeholder_words(
    pace: video_plan.Pace,
) -> None:
    """t5 B13, B15: when the AI cannot plan, the plan left to write keeps the pace chosen,
    shows the person and the product picture chosen, and cannot be made while the hook's and
    the ending's words are still the placeholder's."""
    board = video_director.placeholder(
        "Fresh mango pickle", "indirect", pace, 30, presenter=True, product=True
    )
    found = video_plan.check(board, target_seconds=30, has_presenter=True, has_product_picture=True)
    blocks = {(f.code, f.where) for f in found if f.severity == "block"}
    assert ("words_missing", "hook") in blocks
    assert ("words_missing", "ending") in blocks
    assert not {c for c, _ in blocks} & {
        "shot_too_long",
        "shot_too_short",
        "one_start_picture",
        "presenter_missing",
        "product_picture_missing",
        "same_camera",
        "flat_rhythm",
    }
    assert all(s.presenter != s.use_product_picture for s in board.scenes)
    assert any(s.presenter for s in board.scenes)
    assert any(s.use_product_picture for s in board.scenes)

    # r2 N5: the app's own plan of a short video never fails its camera check either.
    for seconds in (15, 20):
        short = video_director.placeholder("Monsoon getaway", "indirect", pace, seconds)
        found_short = video_plan.check(short, target_seconds=seconds)
        assert {f.code for f in found_short if f.severity == "block"} == {"words_missing"}

    # Once the person writes the words, those checks pass.
    written = board.model_copy(
        update={
            "hook": board.hook.model_copy(update={"on_screen": "Ready for summer?"}),
            "ending": board.ending.model_copy(update={"on_screen": "Order today"}),
        }
    )
    again = video_plan.check(
        written, target_seconds=30, has_presenter=True, has_product_picture=True
    )
    assert "words_missing" not in {f.code for f in again}

    # The person's own words are kept, and only one of the two chosen is ticked when one is.
    own = video_director.placeholder(
        "Fresh mango pickle", "indirect", pace, 20, "Hot or mild?", product=True
    )
    assert own.hook.on_screen == "Hot or mild?"
    assert all(s.use_product_picture and not s.presenter for s in own.scenes)
    even = plan()
    even["scenes"] = [{**sc, "seconds": 4.5} for sc in even["scenes"]]
    assert codes(even) == [("flat_rhythm", "scenes")]
    p = plan()
    p["hook"] = {**p["hook"], "seconds": 6, "on_screen": "A fairy tale in Europe every winter"}
    p["scenes"] = [
        *p["scenes"],
        {"visual": "Snow on a rooftop, far", "seconds": 1, "presenter": True},
    ]
    p["ending"] = {"on_screen": "Plan your winter", "seconds": 3, "voice": "Book now."}
    assert codes(p) == [
        ("hook_length", "hook.seconds"),
        ("too_many_words", "hook.on_screen"),
        ("idea_said_outright", "hook.on_screen"),
        ("shot_length", "scenes[3].seconds"),
        ("no_presenter", "scenes[3].presenter"),
        ("voice_without_voice_over", "ending.voice"),
    ]
    # The person's own words stay as they wrote them; a direct idea may be said.
    mine = request(inception="direct", hook_words="Still waiting for winter?")
    assert codes(plan(), mine) == [("changed_own_words", "hook.on_screen")]
    # A Hindi word is one word, vowel signs and all.
    hindi = plan(ending={"on_screen": "बारिश की शाम, चाय", "seconds": 3})
    assert codes(hindi, request(inception="direct")) == []
    # Words a viewer cannot read in the shot's time are blocked too.
    fast = plan(ending={"on_screen": "Plan your winter trip today", "seconds": 1})
    assert ("cannot_be_read", "ending.on_screen") in codes(fast, request(max_words=10))


def test_the_definition_reads_nothing_is_free_active_and_the_eval_set_fits() -> None:
    # Active since its live eval of 2026-12-22 (6 of 6).
    assert video_director.director_active()
    drafted = registry.registry().get(DIRECTOR, 1)
    assert drafted is not None
    assert drafted.status == "active"
    assert drafted.tools_allowed == ()
    assert drafted.actions_prohibited == ("*",)
    assert DIRECTOR in CREDIT_FREE
    assert DIRECTOR not in CREDIT_ACTION
    eval_set = evaluation.eval_sets()[DIRECTOR]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    for case in eval_set.cases:
        VideoDirectorRequest.model_validate(case.input)


# --- the workflow's steps ----------------------------------------------------------------------


class Director:
    """Plans inside the rules it is given, keeping the person's own hook words."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        answer = plan()
        if given.get("hook_words"):
            answer["hook"] = {**answer["hook"], "on_screen": given["hook_words"]}
        return done(json.dumps(answer))


def directors(*, active: bool = True) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "creative_production" / "d4.video_director.v1.yaml"
    base = yaml.safe_load(source.read_text())
    mine = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    others = [d for d in registry.registry().versions() if d.id != DIRECTOR]
    return registry.Registry([*others, mine])


@pytest.fixture
def active_director(monkeypatch: pytest.MonkeyPatch) -> None:
    agents = directors()
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(video_director, "registry", lambda: agents)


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
    test_db: DbHandles, store: S3ObjectStore, t: Team, project_id: UUID, d: Director
) -> str:
    """What the workflow does, step by step in one process."""
    ctx = system(t)
    req = VideoDirectorRunRequest(org_id=UUID(t.org), project_id=project_id)
    ref = f"test/{uuid7()}"
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await steps.prepare(session, ctx, req, ref)
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    gateway = Gateway({"anthropic": d, "backup": d}, ROUTES, BACKUP_PRICES)
    services = AgentServices(gateway, LocalHashingEmbedder(), store)
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(session, ctx, services, step.task_id, final_attempt=True)
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await steps.record(session, ctx, req, step.task_id, ref)
    return step.status


ASK = {
    "title": "Christmas in Vienna",
    "idea": "Christmas in Europe feels like a fairy tale",
    "target_seconds": 20,
    "formats": ["reel", "post"],
    "pace": "slow",
    "hook_words": "Where does snow glow?",
}


@pytest.mark.integration
async def test_without_an_active_director_nobody_can_ask(
    t: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = directors(active=False)
    monkeypatch.setattr(video_director, "registry", lambda: agents)
    assert (await t.call("marketer", "GET", "/video-maker/options")).json()["director"] is False
    asked = await t.call("marketer", "POST", "/video-projects/plan", ASK)
    assert problem(asked) == (409, "director_unavailable")


@pytest.mark.integration
@pytest.mark.usefixtures("active_director")
async def test_the_ai_plans_the_scenes_and_the_person_adjusts_them(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert (await t.call("marketer", "GET", "/video-maker/options")).json()["director"] is True
    assert problem(await t.call("viewer", "POST", "/video-projects/plan", ASK))[0] == 403
    asked = await t.call("marketer", "POST", "/video-projects/plan", ASK)
    assert asked.status_code == 202, asked.text
    project_id = UUID(asked.json()["id"])
    assert asked.json()["status"] == "drafting"
    # While the AI plans it, nobody changes or makes it.
    busy = await t.call("marketer", "PATCH", f"/video-projects/{project_id}", {"title": "New"})
    assert problem(busy) == (409, "being_planned")
    assert problem(await t.call("marketer", "POST", f"/video-projects/{project_id}/make", {}))[
        1
    ] in {"being_planned", "no_video_provider"}
    async with tenant_session(system(t), test_db.app_maker) as session:
        event = await session.scalar(select(OutboxEvent).where(OutboxEvent.entity_id == project_id))
    assert event is not None
    assert event.event_type == video_director.REQUESTED

    director = Director()
    assert await run(test_db, s3_store, t, project_id, director) == "draft"
    given = director.inputs[0]
    assert given["hook_words"] == "Where does snow glow?"
    assert (given["min_shot"], given["words_per_second"]) == (3.0, 1.8)
    assert "fairy" in given["idea_words"]
    assert "in" not in given["idea_words"]
    assert given["voice_over"] is False
    assert given["has_presenter"] is False

    got = (await t.call("viewer", "GET", f"/video-projects/{project_id}")).json()
    board = got["storyboard"]
    assert got["status"] == "draft"
    assert board["hook"]["on_screen"] == "Where does snow glow?"
    assert [s["camera"] for s in board["scenes"]] == ["pan", "static", "orbit"]
    assert board["idea"] == ASK["idea"]
    assert board["pace"] == "slow"
    assert board["why"].startswith("Light and quiet")
    assert not [f for f in got["findings"] if f["severity"] == "block"]
    changed = await t.call("marketer", "PATCH", f"/video-projects/{project_id}", {"title": "Mine"})
    assert changed.status_code == 200, changed.text

    async with tenant_session(system(t), test_db.app_maker) as session:
        instance = await session.scalar(
            select(WorkflowInstance).where(
                WorkflowInstance.trigger_ref == f"video_project:{project_id}"
            )
        )
        assert instance is not None
        assert (instance.definition_key, instance.state) == ("video_director", "qa_review")
        actions = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == project_id)
            .order_by(AuditEvent.seq)
        )
        assert list(actions)[:3] == [
            "video_project.created",
            "video_project.plan_requested",
            "video_project.planned",
        ]

    # Another business sees none of it.
    other = await team(t.client, test_db)
    assert (await other.call("owner", "GET", f"/video-projects/{project_id}")).status_code == 404


@pytest.mark.integration
@pytest.mark.usefixtures("active_director")
async def test_a_director_that_cannot_plan_leaves_a_plan_to_write(
    t: Team, test_db: DbHandles
) -> None:
    asked = await t.call("marketer", "POST", "/video-projects/plan", ASK)
    project_id = UUID(asked.json()["id"])
    ctx = system(t)
    req = VideoDirectorRunRequest(org_id=UUID(t.org), project_id=project_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await steps.fail(session, ctx, req, "The AI director could not plan it.", "x/y")
    assert step.status == "draft"
    got = (await t.call("marketer", "GET", f"/video-projects/{project_id}")).json()
    assert (got["error_kind"], got["error_detail"]) == (
        video_director.FAILED_KIND,
        "The AI director could not plan it.",
    )
    assert got["storyboard"]["hook"]["on_screen"] == "Where does snow glow?"
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(VideoProject, project_id)
        assert row is not None
        assert row.shots == {}
