"""The AI handles the notes on a draft (backlog R.1.3): what the note editor answered is
kept by code. Suggestions it accepts and passages it names become one new version in its
run's name, sent for checks; replies stay on the notes; a passage that is not there once is
left; a version the content refuses changes nothing; the output checks refuse answers that
reach outside the notes."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.agents.contracts import NoteAnswers, NotesRequest
from mos.agents.models import AgentExecution
from mos.agents.validation import CHECKS
from mos.core.db import OrgContext, tenant_session
from mos.creative import note_runs as svc
from mos.creative import qa_team
from mos.creative.models import DraftNoteRun
from mos.workflow import service as workflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master
from tests.test_draft_notes import note, notes, suggest
from tests.test_master_content import approved_brief, move, written

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
def editor_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The note editor as it is once a version of it has passed its evaluation."""
    monkeypatch.setattr(svc, "editor_active", lambda: True)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def ask(t: Team, who: str, subject: dict[str, Any]) -> Any:
    subject_type = "channel_adaptation" if "channel" in subject else "master_content"
    body = {"subject_type": subject_type, "subject_id": subject["id"]}
    return await t.call(who, "POST", "/draft-notes/runs", body)


async def answered(
    t: Team, test_db: DbHandles, run_id: str, *answers: dict[str, Any]
) -> DraftNoteRun:
    """What the workflow does once the note editor answered, without Temporal: the ask is
    started, the agent's run is stored as the runtime stores it, and its answers are kept."""
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as s:
        made = await workflow.create_instance(
            s,
            ctx,
            brand_id=UUID(t.brand),
            definition_key="draft_notes",
            definition_version=1,
            trigger_type="event",
            trigger_ref=f"draft_note_run:{run_id}",
        )
        await svc.start(s, ctx, UUID(run_id), made.id)
        run = AgentExecution(
            organization_id=UUID(t.org),
            brand_id=UUID(t.brand),
            agent_id=svc.EDITOR,
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_tool_loop",
            runtime_version=1,
            input_contract="creative.notes_request@1",
            output_contract=svc.ANSWERS_CONTRACT,
            input_hash="1" * 64,
            status="succeeded",
            output={"answers": list(answers), "confidence": "high"},
            tool_calls=[],
            cost_nanos=0,
            cost_limit_nanos=500_000_000,
            currency="USD",
            over_limit=False,
            latency_ms=10,
            requested_by_type="workflow",
        )
        s.add(run)
        await s.flush()
        row = await svc.record_answer(s, ctx, UUID(run_id), run.id)
        await s.refresh(row)
        return row


async def test_the_ai_accepts_changes_and_answers_and_its_version_goes_for_checks(
    t: Team, test_db: DbHandles, editor_on: None
) -> None:
    master = await written(t, await approved_brief(t))
    first = await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    asked = (
        await note(
            t,
            "approver",
            master,
            field="body",
            kind="comment",
            quote="and how to plan them",
            body="Too vague. Say it is a weekend plan.",
        )
    ).json()
    which = (
        await note(t, "approver", master, field="body", kind="comment", body="Which five?")
    ).json()
    stale = await suggest(t, "approver", master, "body", "Five hill", "Six hill")

    # Only someone who writes asks, on a draft with open notes, once at a time.
    assert problem(await ask(t, "viewer", master)) == (403, "forbidden")
    r = await ask(t, "marketer", master)
    assert r.status_code == 202, r.text
    run = r.json()
    assert (run["status"], len(run["note_ids"])) == ("requested", 4)
    assert problem(await ask(t, "marketer", master)) == (409, "notes_in_progress")

    # What the agent is given: the texts, and the notes by ref in order.
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(DraftNoteRun, UUID(run["id"]))
        assert row is not None
        given: NotesRequest = await svc.editor_input(s, row)
    assert given.content == "master content"
    assert [(n.ref, n.kind, n.field) for n in given.notes] == [
        ("n1", "suggestion", "headline"),
        ("n2", "comment", "body"),
        ("n3", "comment", "body"),
        ("n4", "suggestion", "body"),
    ]
    assert {f.name for f in given.fields} >= {"headline", "body", "concept", "core_message"}

    done = await answered(
        t,
        test_db,
        run["id"],
        {"ref": "n1", "action": "accept"},
        {
            "ref": "n2",
            "action": "change",
            "changes": [
                {
                    "field": "body",
                    "quote": "Five hill stations within two hours of a metro, and how to plan them",
                    "replacement": "A weekend plan for each of five hill stations near a metro",
                }
            ],
            "reply": "Said it is a weekend plan.",
        },
        {"ref": "n3", "action": "reply", "reply": "I was not given their names. Which five?"},
        {"ref": "n4", "action": "accept"},  # its words were changed by n2: left open
    )
    assert (done.status, done.reason) == ("done", None)
    assert done.outcome == {
        first["id"]: "applied",
        asked["id"]: "applied",
        which["id"]: "answered",
        stale["id"]: svc.GONE,
    }

    new = (await t.call("viewer", "GET", f"/master-content/{done.result_version_id}")).json()
    assert (new["version"], new["status"], new["based_on_id"]) == (2, "in_qa", master["id"])
    assert new["headline"] == "Escape the heat in the hills"
    assert new["body"] == "A weekend plan for each of five hill stations near a metro."
    # Written by the agent's run, so a person who may approve can decide on it.
    assert (new["author_type"], new["agent_execution_id"]) == (
        "agent",
        str(done.agent_execution_id),
    )
    listed = await notes(t, new)
    by_id = {n["id"]: n for n in listed["notes"]}
    assert by_id[first["id"]]["status"] == "applied"
    assert (by_id[asked["id"]]["status"], by_id[asked["id"]]["reply"]) == (
        "applied",
        "Said it is a weekend plan.",
    )
    assert (by_id[which["id"]]["status"], by_id[which["id"]]["replied_by_type"]) == (
        "answered",
        "agent",
    )
    assert by_id[stale["id"]]["status"] == "open"
    assert [r["status"] for r in listed["runs"]] == ["done"]
    # Not before the QA team has read the new version (t5-03): the workflow asks it next.
    decide = {"status": "approved", "note": None}
    early = await t.call("approver", "POST", f"/master-content/{new['id']}/status", decide)
    assert problem(early) == (409, "qa_not_passed")
    async with tenant_session(system(t), test_db.app_maker) as s:
        finished = await s.get(DraftNoteRun, done.id)
        assert finished is not None
        await qa_team.after_notes(s, system(t), finished)
    assert (await move(t, "approver", new, "approved")).status_code == 200

    # The same answers again change nothing more.
    async with tenant_session(system(t), test_db.app_maker) as s:
        again = await svc.record_answer(s, system(t), done.id, done.agent_execution_id)  # type: ignore[arg-type]
        assert again.result_version_id == done.result_version_id


async def test_only_replies_write_no_version_and_a_refused_version_changes_nothing(
    t: Team, test_db: DbHandles, editor_on: None
) -> None:
    master = await approved_master(t)
    drafted = await adapt(
        t, master, channel="x", format="post", copy={"text": "Five hill stations."}
    )
    a = drafted.json()
    assert problem(await ask(t, "marketer", a)) == (409, "no_open_notes")
    long = await suggest(t, "approver", a, "text", "stations.", "stations. " + "x" * 300)

    run = (await ask(t, "marketer", a)).json()
    failed = await answered(t, test_db, run["id"], {"ref": "n1", "action": "accept"})
    assert failed.status == "failed"
    assert "refused" in (failed.reason or "")
    assert failed.result_version_id is None
    listed = await notes(t, a)
    assert [n["status"] for n in listed["notes"]] == ["open"]
    assert (listed["status"], listed["version"]) == ("draft", 1)

    # Asked again, it answers instead: the note is answered and no version is written.
    run = (await ask(t, "marketer", a)).json()
    replied = await answered(
        t,
        test_db,
        run["id"],
        {"ref": "n1", "action": "reply", "reply": "That would take the post over 280 characters."},
    )
    assert (replied.status, replied.result_version_id) == ("done", None)
    assert replied.outcome == {long["id"]: "answered"}
    after = await notes(t, a)
    assert (after["notes"][0]["status"], after["status"]) == ("answered", "draft")

    # In QA there is nothing to ask for.
    assert (
        await t.call("marketer", "POST", f"/adaptations/{a['id']}/status", {"status": "in_qa"})
    ).status_code == 200
    assert problem(await ask(t, "marketer", a)) == (409, "version_not_draft")


async def test_the_ai_is_not_offered_until_its_editor_has_an_active_version(
    t: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    master = await written(t, await approved_brief(t))
    await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    monkeypatch.setattr(svc, "editor_active", lambda: False)
    listed = await t.call(
        "marketer", "GET", f"/draft-notes?subject_type=master_content&subject_id={master['id']}"
    )
    assert listed.json()["ai_can_handle"] is False
    refused = await ask(t, "marketer", master)
    assert problem(refused) == (409, "editor_unavailable")
    monkeypatch.setattr(svc, "editor_active", lambda: True)
    again = await t.call(
        "marketer", "GET", f"/draft-notes?subject_type=master_content&subject_id={master['id']}"
    )
    assert again.json()["ai_can_handle"] is True


def test_answers_that_reach_outside_the_notes_are_blocked() -> None:
    given = NotesRequest.model_validate(
        {
            "brand_name": "Skyline",
            "language": "en-IN",
            "content": "master content",
            "fields": [
                {"name": "body", "text": "Five hills. Five hills near you. Save on hotels."}
            ],
            "claims": [],
            "notes": [
                {"ref": "n1", "field": "body", "kind": "comment", "comment": "Shorter."},
                {
                    "ref": "n2",
                    "field": "body",
                    "kind": "suggestion",
                    "quote": "near",
                    "replacement": "by",
                },
            ],
        }
    )

    def codes(*answers: dict[str, Any]) -> set[str]:
        output = NoteAnswers.model_validate({"answers": list(answers), "confidence": "high"})
        return {i.code for i in CHECKS["creative.note_answers@1"](output, given, frozenset())}

    change = {"field": "body", "quote": "Save on hotels.", "replacement": "Save."}
    ok = (
        {"ref": "n1", "action": "change", "changes": [change]},
        {"ref": "n2", "action": "accept"},
    )
    assert codes(*ok) == set()
    assert codes(ok[0]) == {"note_unanswered"}
    assert codes(*ok, {"ref": "n9", "action": "reply", "reply": "x"}) == {"unknown_note"}
    assert codes(ok[1], ok[1], ok[0]) == {"duplicate_note"}
    assert codes({"ref": "n1", "action": "accept"}, ok[1]) == {"accept_not_possible"}
    assert codes({"ref": "n1", "action": "reply", "reply": " "}, ok[1]) == {"reply_missing"}
    assert codes({"ref": "n1", "action": "change"}, ok[1]) == {"no_change"}
    twice = {"field": "body", "quote": "Five hills", "replacement": "Six hills"}
    assert codes({"ref": "n1", "action": "change", "changes": [twice]}, ok[1]) == {
        "passage_not_found"
    }
    offer = {"field": "body", "quote": "Save on hotels.", "replacement": "Save 50% on hotels."}
    assert "unsupported_figure" in codes(
        {"ref": "n1", "action": "change", "changes": [offer]}, ok[1]
    )
