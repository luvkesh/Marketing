"""The trend scout (owner's ask 2026-12-21: "spot big trends even without any sources"): its
contract and guard, its eval set, the ``TrendScout`` steps, and the Studio's caught list. A
person asks; the agent names big events and viral trends ahead from what it knows; the
Studio shows them as the AI team's suggestions (estimates) that a person keeps as
inspirations."""

import json
import re
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import evaluation, registry
from mos.agents.contracts import TrendScoutFindings, TrendScoutItem, TrendScoutRequest
from mos.agents.definition import AgentDefinition
from mos.agents.runtime import CREDIT_ACTION
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import claims
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, trend_scout
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import TrendScoutRunRequest
from mos.outbox.models import OutboxEvent
from mos.research import trend_scouts
from mos.research.models import TrendScout
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

SCOUT = trend_scouts.SCOUT
INPUT = re.compile(r'<input contract="trend_scout.request@1">\n(.*)\n</input>', re.S)
TODAY = date(2026, 12, 21)


# --- contract, guard and eval set -------------------------------------------------------------


def request() -> TrendScoutRequest:
    return TrendScoutRequest(
        brand_name="Skyline Travel",
        industry="Travel",
        countries=["IN"],
        today=TODAY,
        horizon_days=90,
        known=["Republic Day"],
    )


def found(**item: Any) -> dict[str, Any]:
    base = {
        "kind": "event",
        "title": "Oscars night",
        "starts_on": "2027-03-14",
        "where": "world",
        "why": "Everyone talks about the winners.",
        "post_idea": "Our travel picks for each best picture nominee's setting.",
        "sure": "high",
    }
    return {**base, **item}


def codes(items: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    output = TrendScoutFindings.model_validate(
        {"summary": "Big moments.", "items": items, "knowledge_note": "Check.", "confidence": "low"}
    )
    return [
        (i.code, i.severity, i.path) for i in validate("trend_scout.findings@1", output, request())
    ]


def test_items_fall_in_the_window_in_a_place_asked_about_once() -> None:
    assert codes([found()]) == []
    assert codes(
        [
            found(),
            found(title="oscars  NIGHT"),
            found(title="Super Bowl", where="US"),
            found(title="Old final", starts_on="2026-12-01", ends_on="2026-12-10"),
            found(title="Far away cup", starts_on="2027-06-01"),
            found(title="A dateless event", starts_on=None),
            found(title="Republic Day", starts_on="2027-01-26", where="IN"),
            found(kind="trend", title="A viral meme format", starts_on=None),
        ]
    ) == [
        ("duplicate_item", "block", "items[1].title"),
        ("unknown_place", "block", "items[2].where"),
        ("already_over", "block", "items[3].ends_on"),
        ("beyond_horizon", "block", "items[4].starts_on"),
        ("event_without_date", "block", "items[5].starts_on"),
        ("already_known", "flag", "items[6].title"),
    ]
    with pytest.raises(ValueError, match="before"):
        TrendScoutItem.model_validate(found(starts_on="2027-03-14", ends_on="2027-03-01"))


def test_the_definition_reads_nothing_costs_a_report_and_the_eval_set_fits() -> None:
    definition = registry.registry().get(SCOUT, 1)
    assert definition is not None
    # Active since its live eval of 2026-12-21.
    assert definition.status == "active"
    assert definition.tools_allowed == ()
    assert definition.actions_prohibited == ("*",)
    assert CREDIT_ACTION[SCOUT] == "report"
    eval_set = evaluation.eval_sets()[SCOUT]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    for case in eval_set.cases:
        TrendScoutRequest.model_validate(case.input)


# --- the workflow's steps ----------------------------------------------------------------------


class Scout:
    """Names an event, a trend, one the app shows already and one in a far country."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        today = date.fromisoformat(given["today"])
        soon = (today + timedelta(days=30)).isoformat()
        known = given["known"][0] if given["known"] else "Nothing known"
        answer = {
            "summary": "A big award night and a meme format.",
            "items": [
                found(title="The big award night", starts_on=soon),
                found(kind="trend", title="Open-world game launch memes", starts_on=None),
                found(title=known, starts_on=soon, where=given["countries"][0]),
            ],
            "knowledge_note": "Dates are from what I knew at training time: check them.",
            "confidence": "medium",
        }
        return done(json.dumps(answer))


def scouts(*, active: bool = True) -> registry.Registry:
    source = registry.DEFINITIONS_DIR / "research" / "d2.trend_scout.v1.yaml"
    base = yaml.safe_load(source.read_text())
    mine = AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
    return registry.Registry([d for d in registry.registry().versions() if d.id != SCOUT] + [mine])


@pytest.fixture
def active_scout(monkeypatch: pytest.MonkeyPatch) -> None:
    agents = scouts()
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(trend_scouts, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def run(test_db: DbHandles, store: S3ObjectStore, t: Team, scout_id: UUID, s: Scout) -> str:
    """What the workflow does, step by step in one process."""
    ctx = system(t)
    req = TrendScoutRunRequest(org_id=UUID(t.org), scout_id=scout_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await trend_scout.prepare(session, ctx, req, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    gateway = Gateway({"anthropic": s, "backup": s}, ROUTES, BACKUP_PRICES)
    services = AgentServices(gateway, LocalHashingEmbedder(), store)
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(session, ctx, services, step.task_id, final_attempt=True)
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await trend_scout.record(session, ctx, req, step.task_id)
    return step.status


async def a_festival(t: Team, test_db: DbHandles) -> str:
    """A festival the app shows already (the scout is told to skip it)."""
    async with tenant_session(system(t), test_db.app_maker) as session:
        today = await claims.today(session, UUID(t.brand))
    day = (today + timedelta(days=30)).isoformat()
    body = {"name": "Kite Festival", "kind": "festival", "starts_on": day, "ends_on": day}
    r = await t.call("owner", "POST", "/season-events", body)
    assert r.status_code == 201, r.text
    return "Kite Festival"


@pytest.mark.integration
async def test_without_an_active_scout_nobody_can_ask(
    t: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = scouts(active=False)
    monkeypatch.setattr(trend_scouts, "registry", lambda: agents)
    state = await t.call("marketer", "GET", "/trend-scouts/latest")
    assert state.json() == {"ready": False, "latest": None}
    assert problem(await t.call("marketer", "POST", "/trend-scouts")) == (409, "scout_not_ready")


@pytest.mark.integration
@pytest.mark.usefixtures("active_scout")
async def test_the_ai_team_names_big_moments_and_people_keep_them_as_inspirations(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    festival = await a_festival(t, test_db)
    assert problem(await t.call("viewer", "POST", "/trend-scouts"))[0] == 403
    asked = await t.call("marketer", "POST", "/trend-scouts")
    assert asked.status_code == 202, asked.text
    assert asked.json()["status"] == "requested"
    assert problem(await t.call("owner", "POST", "/trend-scouts")) == (409, "scout_running")
    scout_id = UUID(asked.json()["id"])
    async with tenant_session(system(t), test_db.app_maker) as session:
        event = await session.scalar(select(OutboxEvent).where(OutboxEvent.entity_id == scout_id))
    assert event is not None
    assert event.event_type == trend_scouts.REQUESTED

    scout = Scout()
    assert await run(test_db, s3_store, t, scout_id, scout) == "found"
    given = scout.inputs[0]
    assert given["countries"] == ["IN"]
    assert festival in given["known"]
    assert given["horizon_days"] == trend_scouts.HORIZON_DAYS

    state = (await t.call("viewer", "GET", "/trend-scouts/latest")).json()
    assert state["ready"] is True
    # The festival it named again is left out: the app shows it already.
    assert (state["latest"]["status"], state["latest"]["items"]) == ("found", 2)
    caught = (await t.call("viewer", "GET", "/inspirations/caught")).json()
    spotted = [c for c in caught if c["kind"] == "scout"]
    assert [c["title"] for c in spotted] == ["Open-world game launch memes", "The big award night"]
    assert {c["classification"] for c in spotted} == {"estimated"}
    assert spotted[1]["post_idea"].startswith("Our travel picks")
    assert any(c["kind"] == "season" and c["title"] == festival for c in caught)

    kept = await t.call(
        "marketer",
        "POST",
        "/inspirations",
        {
            "kind": "note",
            "source": "caught",
            "title": spotted[0]["title"],
            "caught_ref": spotted[0]["ref"],
        },
    )
    assert kept.status_code == 201, kept.text
    assert kept.json()["caught_ref"] == spotted[0]["ref"]

    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(TrendScout, scout_id)
        assert row is not None
        assert row.workflow_instance_id is not None
        instance = await session.get(WorkflowInstance, row.workflow_instance_id)
        assert instance is not None
        assert (instance.definition_key, instance.state) == ("trend_scout", "qa_review")
        actions = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == scout_id)
            .order_by(AuditEvent.seq)
        )
        assert list(actions) == [
            "research.trend_scout_requested",
            "research.trend_scout_started",
            "research.trend_scout_found",
        ]

    # Asking again works once the run is done; another business sees none of it.
    assert (await t.call("owner", "POST", "/trend-scouts")).status_code == 202
    other = await team(t.client, test_db)
    assert (await other.call("owner", "GET", "/trend-scouts/latest")).json()["latest"] is None
    theirs = (await other.call("owner", "GET", "/inspirations/caught")).json()
    assert not [c for c in theirs if c["kind"] == "scout"]


@pytest.mark.integration
@pytest.mark.usefixtures("active_scout")
async def test_a_scout_that_cannot_answer_fails_so_people_can_ask_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    asked = await t.call("marketer", "POST", "/trend-scouts")
    scout_id = UUID(asked.json()["id"])
    ctx = system(t)
    req = TrendScoutRunRequest(org_id=UUID(t.org), scout_id=scout_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await trend_scout.fail(session, ctx, req, "The trend scout workflow failed.")
    assert step.status == "failed"
    state = (await t.call("marketer", "GET", "/trend-scouts/latest")).json()
    assert (state["latest"]["status"], state["latest"]["reason"]) == (
        "failed",
        "The trend scout workflow failed.",
    )
    assert (await t.call("marketer", "POST", "/trend-scouts")).status_code == 202
