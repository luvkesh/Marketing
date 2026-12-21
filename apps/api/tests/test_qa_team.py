"""The QA team (backlog Q.1): the Brand Guardian and the content critic review every draft
after the checks. The critic is strict on the AI team's work and moderate on a person's;
a failed review sends the AI's version back to its writer; a person's own version sent to
QA gets a QA team run; and a review's findings become notes in a click."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from temporalio.client import Client

from mos.agents import registry
from mos.agents.contracts import CriticRequest, CriticReview, NoteField
from mos.agents.definition import AgentDefinition
from mos.agents.validation import CHECKS
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import qa_team, read_aloud
from mos.creative.models import DraftNote, QaTeamRun
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.types import QaTeamReport, QaTeamRunRequest
from mos.orchestration.workflows import QaTeamWorkflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_content_production_workflow import (
    INPUT,
    Scripted,
    ask,
    copy,
    produce,
    state_of,
    verdict,
    workers,
)
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_model_gateway import done

WRITER = "d4.copywriter"


def critic(
    kind: str = "pass", score: int = 92, *issues: dict[str, Any], strengths: int = 1
) -> dict[str, Any]:
    return {
        "verdict": kind,
        "score": score,
        "strengths": ["A clear offer"][:strengths],
        "issues": list(issues),
        "confidence": "high",
    }


def issue(**fields: Any) -> dict[str, Any]:
    return {
        "severity": "major",
        "lens": "hook",
        "field": "headline",
        "quote": "Beat the heat in the hills",
        "replacement": "Swap the heat for misty hill mornings",
        "problem": "The headline is generic.",
        **fields,
    }


class Team3(Scripted):
    """Copies for the copywriter, verdicts for the guardian, reviews for the critic."""

    name = "scripted"

    def __init__(
        self,
        copies: list[dict[str, Any]],
        verdicts: list[dict[str, Any]],
        critiques: list[dict[str, Any]],
    ) -> None:
        super().__init__(copies, verdicts)
        self.critiques = list(critiques)

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        contract, given = match[1], json.loads(match[2])
        self.seen.append(contract)
        self.inputs.append(given)
        if contract == "creative.copy_request@1":
            return done(json.dumps(self.copies.pop(0)))
        if contract == "qa.critic_request@1":
            return done(json.dumps(self.critiques.pop(0)))
        assert contract == "brand_guardian.request@1", contract
        return done(json.dumps(self.verdicts.pop(0)))


def with_team(monkeypatch: pytest.MonkeyPatch, *, writer: bool = True) -> None:
    """The real definitions, with the copywriter and the content critic active."""
    swapped = []
    for path, active in (
        (registry.DEFINITIONS_DIR / "creative_production" / "d4.copywriter.v1.yaml", writer),
        (registry.DEFINITIONS_DIR / "qa_governance" / "d5.content_critic.v1.yaml", True),
    ):
        base = yaml.safe_load(path.read_text())
        swapped.append(
            AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})
        )
    ids = {d.id for d in swapped}
    real = [d for d in registry.registry().versions() if d.id not in ids]
    agents = registry.Registry([*real, *swapped])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    monkeypatch.setattr(qa_team, "registry", lambda: agents)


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


# --- Code: readings, strictness, validation --------------------------------------------------


def test_words_a_voice_can_read_two_ways_are_found_once() -> None:
    found = read_aloud.found(["We read every review.", "Read on, and go LIVE at 9. We read."])
    assert [f.split(":")[0] for f in found] == ["read", "live"]
    assert '"red"' in found[0]
    assert read_aloud.found(["Hills and chai"]) == []


def test_the_ai_teams_work_is_held_to_a_strict_standard_and_a_persons_to_a_fair_one() -> None:
    def review(kind: str, score: int, *severities: str) -> CriticReview:
        return CriticReview.model_validate(
            critic(kind, score, *[issue(severity=s) for s in severities])
        )

    good = review("pass", 92)
    polish = review("pass", 88, "minor")
    weak = review("revise", 70, "major")
    low = review("pass", 80)
    broken = review("revise", 60, "blocking")
    hopeless = review("reject", 30)
    assert [qa_team.critic_passed(r, "strict") for r in (good, polish, weak, low)] == [
        True,
        True,
        False,
        False,
    ]
    assert [qa_team.critic_passed(r, "moderate") for r in (good, weak, low)] == [True] * 3
    assert not qa_team.critic_passed(broken, "moderate")
    assert not qa_team.critic_passed(hopeless, "moderate")


def critic_request(**fields: Any) -> CriticRequest:
    return CriticRequest(
        brand_name="Skyline",
        language="en-IN",
        content="instagram post",
        made_by="ai_team",
        strictness="strict",
        fields=[NoteField(name="caption", text="Beat the heat. Up to 20% off hotels.")],
        **fields,
    )


def codes(output: dict[str, Any], given: CriticRequest | None = None) -> list[str]:
    check = CHECKS["qa.critic_review@1"]
    found = check(CriticReview.model_validate(output), given or critic_request(), frozenset())
    return [i.code for i in found if i.severity == "block"]


def test_a_critics_fix_lands_where_it_was_meant_and_invents_no_offer() -> None:
    fix = {"field": "caption", "quote": "Beat the heat.", "replacement": "Escape the heat."}
    assert codes(critic("revise", 80, issue(**fix))) == []
    assert codes(critic("revise", 80, issue(field="caption", quote="Not there"))) == [
        "passage_not_found"
    ]
    assert codes(critic("revise", 80, issue(field="body"))) == ["passage_not_found"]
    no_quote = issue(field="caption", quote=None, replacement="Something else")
    assert codes(critic("revise", 80, no_quote)) == ["replacement_without_quote"]
    same = issue(field="caption", quote="Beat the heat.", replacement="Beat the heat.")
    assert codes(critic("revise", 80, same)) == ["nothing_changes"]
    more = issue(field="caption", quote="Up to 20% off", replacement="Up to 50% off")
    assert codes(critic("revise", 80, more)) == ["unsupported_figure"]
    kept = issue(field="caption", quote="Up to 20% off hotels.", replacement="20% off hotels.")
    assert codes(critic("revise", 80, kept)) == []
    blocking = issue(severity="blocking", field=None, quote=None, replacement=None)
    assert codes(critic("pass", 95, blocking)) == ["pass_with_blocking_issue"]


# --- The AI team's work: strict, in the production workflow ----------------------------------


@pytest.mark.temporal
async def test_the_critic_sends_weak_ai_copy_back_and_passes_the_rewrite(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_team(monkeypatch)
    brief = await approved_brief(t)
    provider = Team3(
        [copy(), copy("Misty mornings, two hours away")],
        [verdict("pass"), verdict("pass")],
        [critic("revise", 70, issue()), critic("pass", 93)],
    )
    production_id = await ask(t, brief)

    report = await produce(temporal_client, settings, test_db, s3_store, t, production_id, provider)

    assert (report.status, report.cycles, report.reason) == ("ready", 2, None)
    assert provider.seen == [
        "creative.copy_request@1",
        "brand_guardian.request@1",
        "qa.critic_request@1",
        "creative.copy_request@1",
        "brand_guardian.request@1",
        "qa.critic_request@1",
    ]
    asked = provider.inputs[2]
    assert (asked["made_by"], asked["strictness"], asked["read_aloud"]) == (
        "ai_team",
        "strict",
        False,
    )
    assert {f["name"] for f in asked["fields"]} >= {"headline", "body", "cta"}
    revise = provider.inputs[3]["revise"]
    assert revise["problems"][0].startswith("headline: hook: The headline is generic.")
    assert "Swap the heat for misty hill mornings" in revise["problems"][0]

    row, instance, tasks = await state_of(test_db, t, production_id)
    assert instance.state == "qa_review"
    assert sorted(tasks) == [
        "critique-1",
        "critique-2",
        "review-1",
        "review-2",
        "write-1",
        "write-2",
    ]
    assert tasks["write-1"].state == "revision_required"
    assert (tasks["write-1"].state_reason or "").startswith("Content review: major: hook")
    assert tasks["write-2"].state == "approved"
    r = await t.call(
        "approver",
        "GET",
        f"/qa-reviews?subject_type=master_content&subject_id={row.master_content_id}",
    )
    assert r.status_code == 200, r.text
    ai = [x for x in r.json() if x["stage"] == "final"]
    assert [x["checks"][0]["check"] for x in ai] == ["d5.content_critic", "d5.brand_guardian"]
    assert (ai[0]["checks"][0]["score"], ai[0]["checks"][0]["strictness"]) == (93, "strict")
    approved = await move_master(t, "approver", {"id": str(row.master_content_id)}, "approved")
    assert approved.status_code == 200, approved.text


# --- A person's own version: moderate, in a QA team run --------------------------------------


@pytest.mark.temporal
async def test_a_persons_version_sent_to_qa_is_reviewed_fairly_and_fixed_in_a_click(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_team(monkeypatch)
    brief = await approved_brief(t)
    mine = await written(t, brief)
    sent = await move_master(t, "marketer", mine, "in_qa")
    assert sent.status_code == 200, sent.text
    path = f"/qa-team/runs?subject_type=master_content&subject_id={mine['id']}"
    runs = (await t.call("marketer", "GET", path)).json()
    assert [(r["trigger"], r["status"], r["reviewers"]) for r in runs] == [
        ("sent_to_qa", "requested", ["d5.brand_guardian", "d5.content_critic"])
    ]
    again = await t.call(
        "marketer",
        "POST",
        "/qa-team/runs",
        {"subject_type": "master_content", "subject_id": mine["id"]},
    )
    assert (again.status_code, again.json()["id"]) == (202, runs[0]["id"])  # one open at once

    body_fix = issue(
        lens="clarity",
        field="body",
        quote="Five hill stations within two hours of a metro",
        replacement="Five cool hill stations, each under two hours from a metro",
        problem="Say why the reader should care.",
    )
    advice = issue(
        severity="minor",
        lens="call_to_action",
        field=None,
        quote=None,
        replacement=None,
        problem="There is no call to action.",
        advice="End with one clear next step.",
    )
    provider = Team3([], [verdict("pass")], [critic("revise", 78, body_fix, advice)])
    request = QaTeamRunRequest(org_id=UUID(t.org), run_id=UUID(runs[0]["id"]))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        report = await asyncio.wait_for(
            temporal_client.execute_workflow(
                QaTeamWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )
    assert isinstance(report, QaTeamReport)
    assert (report.status, report.reason) == ("done", None)
    asked = provider.inputs[1]
    assert (asked["made_by"], asked["strictness"]) == ("person", "moderate")

    run = (await t.call("marketer", "GET", path)).json()[0]
    assert run["outcome"]["checks"] == "passed"
    assert run["outcome"]["d5.brand_guardian"]["outcome"] == "passed"
    # Moderate: the major issue is advice, so the person's version may still be approved.
    assert run["outcome"]["d5.content_critic"]["outcome"] == "passed"
    review_id = run["outcome"]["d5.content_critic"]["review_id"]

    fixed = await t.call("marketer", "POST", f"/qa-reviews/{review_id}/fixes", {})
    assert fixed.status_code == 201, fixed.text
    assert len(fixed.json()["note_ids"]) == 2
    twice = await t.call("marketer", "POST", f"/qa-reviews/{review_id}/fixes", {})
    assert twice.json()["note_ids"] == []  # already open
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        notes = list(
            await s.scalars(
                select(DraftNote)
                .where(DraftNote.made_on_id == UUID(mine["id"]))
                .order_by(DraftNote.created_at, DraftNote.id)
            )
        )
        team_run = await s.get(QaTeamRun, UUID(run["id"]))
    assert [(n.kind, n.field, n.quote, n.replacement) for n in notes] == [
        (
            "suggestion",
            "body",
            "Five hill stations within two hours of a metro",
            "Five cool hill stations, each under two hours from a metro",
        ),
        ("comment", "concept", None, None),
    ]
    assert notes[1].body == "There is no call to action. Suggestion: End with one clear next step."
    assert team_run is not None
    assert team_run.finished_at is not None

    approved = await move_master(t, "approver", mine, "approved")
    assert approved.status_code == 200, approved.text


async def test_the_team_is_off_until_its_reviewers_are_active(t: Team) -> None:
    team_now = (await t.call("viewer", "GET", "/qa-team")).json()
    assert [r["agent_id"] for r in team_now["reviewers"]] == [
        "d5.brand_guardian",
        "d5.content_critic",
    ]
    assert team_now["strict_score"] == qa_team.STRICT_SCORE
    brief = await approved_brief(t)
    mine = await written(t, brief)
    asked = await t.call(
        "viewer",
        "POST",
        "/qa-team/runs",
        {"subject_type": "master_content", "subject_id": mine["id"]},
    )
    assert asked.status_code == 403, asked.text


@pytest.mark.temporal
async def test_fix_it_for_me_takes_the_version_back_to_draft_and_asks_the_ai(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_team(monkeypatch)
    brief = await approved_brief(t)
    mine = await written(t, brief)
    assert (await move_master(t, "marketer", mine, "in_qa")).status_code == 200
    path = f"/qa-team/runs?subject_type=master_content&subject_id={mine['id']}"
    run_id = (await t.call("marketer", "GET", path)).json()[0]["id"]
    blocking = issue(
        severity="blocking",
        lens="grammar_spelling",
        field="headline",
        quote="Beat the heat in the hills",
        replacement="Beat the heat in the hills!",
        problem="Test fix.",
    )
    provider = Team3([], [verdict("pass")], [critic("revise", 60, blocking)])
    request = QaTeamRunRequest(org_id=UUID(t.org), run_id=UUID(run_id))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, provider)
    async with orchestration, agents:
        await asyncio.wait_for(
            temporal_client.execute_workflow(
                QaTeamWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            ),
            timeout=120,
        )
    run = (await t.call("marketer", "GET", path)).json()[0]
    # Even moderately reviewed, a blocking issue stops approval.
    assert run["outcome"]["d5.content_critic"]["outcome"] == "failed"
    refused = await move_master(t, "approver", mine, "approved")
    assert (refused.status_code, refused.json()["code"]) == (409, "qa_not_passed")

    review_id = run["outcome"]["d5.content_critic"]["review_id"]
    fixed = await t.call(
        "marketer", "POST", f"/qa-reviews/{review_id}/fixes", {"findings": [0], "ai": True}
    )
    assert fixed.status_code == 201, fixed.text
    assert fixed.json()["note_run_id"] is not None
    now = (await t.call("marketer", "GET", f"/master-content/{mine['id']}")).json()
    assert now["status"] == "draft"
    out = await t.call("viewer", "POST", f"/qa-reviews/{review_id}/fixes", {})
    assert out.status_code == 403, out.text
