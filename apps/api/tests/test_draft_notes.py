"""Notes on a draft: a reviewer comments on a field or suggests a change to a passage
instead of rejecting the version with one note; applying writes a new version in the name
of whoever applies; the writer may answer instead; deciding closes what is left."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import draft_notes as svc
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, approved_master
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_master_content import approved_brief, move, written

pytestmark = pytest.mark.integration

HEADLINE = "Beat the heat in the hills"
BODY = "Five hill stations within two hours of a metro, and how to plan them."


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def note(t: Team, who: str, subject: dict[str, Any], **fields: Any) -> Response:
    subject_type = "channel_adaptation" if "channel" in subject else "master_content"
    body = {"subject_type": subject_type, "subject_id": subject["id"], **fields}
    return await t.call(who, "POST", "/draft-notes", body)


async def suggest(
    t: Team, who: str, subject: dict[str, Any], field: str, quote: str, replacement: str
) -> dict[str, Any]:
    r = await note(
        t, who, subject, field=field, kind="suggestion", quote=quote, replacement=replacement
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def notes(t: Team, subject: dict[str, Any], who: str = "viewer") -> dict[str, Any]:
    subject_type = "channel_adaptation" if "channel" in subject else "master_content"
    r = await t.call(
        who, "GET", f"/draft-notes?subject_type={subject_type}&subject_id={subject['id']}"
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def apply(t: Team, who: str, subject: dict[str, Any], *ids: str) -> Response:
    subject_type = "channel_adaptation" if "channel" in subject else "master_content"
    body = {"subject_type": subject_type, "subject_id": subject["id"], "note_ids": list(ids)}
    return await t.call(who, "POST", "/draft-notes/apply", body)


async def test_a_reviewer_suggests_changes_and_the_writer_applies_them_as_a_new_version(
    t: Team, test_db: DbHandles
) -> None:
    master = await written(t, await approved_brief(t))
    assert (await move(t, "marketer", master, "in_qa")).status_code == 200

    # Viewers read; only people who write or approve content leave notes.
    refused = await note(t, "viewer", master, field="body", kind="comment", body="Hm")
    assert problem(refused) == (403, "forbidden")
    said = {"field": "headline", "kind": "suggestion"}
    for bad, code in (
        ({**said, "field": "caption", "quote": "x", "replacement": "y"}, "unknown_field"),
        ({**said, "quote": "the heat"}, "suggestion_incomplete"),
        ({**said, "quote": "monsoon", "replacement": "rains"}, "quote_not_found"),
        ({**said, "quote": "the h", "replacement": "a h"}, "quote_ambiguous"),
        ({**said, "quote": "heat", "replacement": "heat"}, "nothing_changes"),
        ({"field": "body", "kind": "comment"}, "comment_required"),
        (
            {"field": "body", "kind": "comment", "body": "x", "replacement": "y"},
            "comment_changes_nothing",
        ),
    ):
        assert problem(await note(t, "approver", master, **bad)) == (422, code), bad

    first = await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    second = await suggest(t, "approver", master, "body", "Five", "Six")
    third = await suggest(t, "approver", master, "body", ", and how to plan them", "")
    asked = await note(
        t, "approver", master, field="body", kind="comment", quote="a metro", body="Which metros?"
    )
    assert asked.status_code == 201, asked.text
    assert (first["status"], first["made_on_version"], first["fits"]) == ("open", 1, None)

    listed = await notes(t, master)
    assert (listed["open"], listed["status"], listed["version"]) == (4, "in_qa", 1)
    assert [(n["kind"], n["fits"]) for n in listed["notes"]] == [
        ("suggestion", True),
        ("suggestion", True),
        ("suggestion", True),
        ("comment", None),
    ]

    # Suggestions go on a draft, by someone who writes; a comment is not applied.
    assert problem(await apply(t, "marketer", master, first["id"])) == (409, "version_not_draft")
    back = await move(t, "approver", master, "draft", "See my notes")
    assert back.status_code == 200, back.text
    assert problem(await apply(t, "viewer", master, first["id"])) == (403, "forbidden")
    assert problem(await apply(t, "marketer", master, asked.json()["id"])) == (
        409,
        "not_an_open_suggestion",
    )
    assert problem(await apply(t, "marketer", master, str(uuid4()))) == (404, "not_found")

    done = await apply(t, "marketer", master, first["id"], second["id"], third["id"])
    assert done.status_code == 201, done.text
    new = (await t.call("viewer", "GET", f"/master-content/{done.json()['subject_id']}")).json()
    assert (new["version"], new["status"], new["based_on_id"]) == (2, "draft", master["id"])
    assert new["headline"] == "Escape the heat in the hills"
    assert new["body"] == "Six hill stations within two hours of a metro."
    assert (new["concept"], new["cta"], new["claim_ids"]) == (
        master["concept"],
        master["cta"],
        master["claim_ids"],
    )
    assert new["author_user_id"] != first["author_user_id"]  # the writer's version
    old = (await t.call("viewer", "GET", f"/master-content/{master['id']}")).json()
    assert (old["status"], old["headline"]) == ("superseded", HEADLINE)  # never edited
    assert {n["status"] for n in done.json()["notes"]} == {"applied"}
    assert {n["applied_in_id"] for n in done.json()["notes"]} == {new["id"]}
    assert problem(await apply(t, "marketer", new, first["id"])) == (409, "not_an_open_suggestion")

    # The comment stays open on the new version; the writer answers it.
    after = await notes(t, new)
    assert [(n["status"], n["made_on_version"]) for n in after["notes"]] == [
        ("applied", 1),
        ("applied", 1),
        ("applied", 1),
        ("open", 1),
    ]
    comment = asked.json()["id"]
    reply = {"reply": "Delhi, Mumbai and Bengaluru; the next version names them."}
    assert problem(await t.call("viewer", "POST", f"/draft-notes/{comment}/reply", reply)) == (
        403,
        "forbidden",
    )
    answered = await t.call("marketer", "POST", f"/draft-notes/{comment}/reply", reply)
    assert answered.status_code == 200, answered.text
    assert (answered.json()["status"], answered.json()["replied_by_type"]) == ("answered", "user")

    # The reviewer who suggested may approve what the writer wrote from it.
    assert (await move(t, "marketer", new, "in_qa")).status_code == 200
    approved = await move(t, "approver", new, "approved")
    assert approved.status_code == 200, approved.text
    closed = await notes(t, new)
    assert [n["status"] for n in closed["notes"]] == ["applied"] * 3 + ["dismissed"]
    assert problem(await note(t, "approver", new, field="body", kind="comment", body="Late")) == (
        409,
        "version_closed",
    )

    system = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(system, test_db.app_maker) as s:
        events = await s.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.action.like("draft_note.%"))
            .order_by(AuditEvent.seq)
        )
        assert list(events) == ["draft_note.added"] * 4 + [
            "draft_note.applied",
            "draft_note.answered",
            "draft_note.closed",
        ]


async def test_a_suggestion_whose_passage_changed_is_not_guessed(t: Team) -> None:
    master = await written(t, await approved_brief(t))
    first = await suggest(t, "approver", master, "headline", "Beat the heat", "Escape the heat")
    clash = await suggest(
        t, "approver", master, "headline", "Beat the heat in", "Skip the crowds in"
    )
    other = await suggest(t, "marketer", master, "body", "Five", "Six")

    # Both change the same words: applying them together refuses the lot, nothing written.
    together = await apply(t, "marketer", master, first["id"], clash["id"], other["id"])
    assert problem(together) == (409, "quote_gone")
    assert together.json()["detail"] == [clash["id"]]
    assert (await notes(t, master))["open"] == 3

    done = await apply(t, "marketer", master, first["id"])
    assert done.status_code == 201, done.text
    new = {"id": done.json()["subject_id"]}
    listed = {n["id"]: n for n in (await notes(t, new))["notes"]}
    assert (listed[clash["id"]]["status"], listed[clash["id"]]["fits"]) == ("open", False)
    assert listed[other["id"]]["fits"] is True

    # Its writer sets it aside; someone else's needs content.approve; it can be reopened.
    setting = {"status": "dismissed"}
    assert problem(
        await t.call("marketer", "POST", f"/draft-notes/{clash['id']}/status", setting)
    ) == (
        403,
        "forbidden",
    )
    mine = await t.call("marketer", "POST", f"/draft-notes/{other['id']}/status", setting)
    assert (mine.status_code, mine.json()["status"]) == (200, "dismissed")
    gone = await t.call("approver", "POST", f"/draft-notes/{clash['id']}/status", setting)
    assert (gone.status_code, gone.json()["resolved_by_type"]) == (200, "user")
    assert problem(
        await t.call("approver", "POST", f"/draft-notes/{clash['id']}/status", setting)
    ) == (
        409,
        "invalid_transition",
    )
    again = await t.call(
        "approver", "POST", f"/draft-notes/{clash['id']}/status", {"status": "open"}
    )
    assert (again.json()["status"], again.json()["resolved_at"]) == ("open", None)
    assert problem(await apply(t, "marketer", new, other["id"])) == (409, "not_an_open_suggestion")


async def test_notes_on_a_channel_version_keep_the_format_limits(t: Team) -> None:
    master = await approved_master(t)
    copy = {"posts": ["Five hill stations, two hours away.", "Book early for the monsoon."]}
    drafted = await adapt(t, master, channel="x", format="thread", copy=copy)
    assert drafted.status_code == 201, drafted.text
    a = drafted.json()

    item = await suggest(t, "approver", a, "posts[1]", "the monsoon", "the rains")
    text = await suggest(t, "approver", a, "posts[0]", "Five", "Six")
    long = await suggest(t, "approver", a, "posts[0]", "away.", "away. " + "x" * 300)
    assert problem(
        await note(t, "approver", a, field="posts[2]", kind="comment", body="Add a third")
    ) == (422, "unknown_field")
    # The channel version's notes are its own: none shows on the master content.
    assert [n["field"] for n in (await notes(t, a))["notes"]] == [
        "posts[1]",
        "posts[0]",
        "posts[0]",
    ]
    assert (await notes(t, master))["notes"] == []

    # A change that breaks the format is refused whole; nothing is cut, no note applied.
    over = await apply(t, "marketer", a, long["id"], item["id"])
    assert problem(over) == (422, "over_format_limit")
    assert (await notes(t, a))["open"] == 3

    done = await apply(t, "marketer", a, item["id"], text["id"])
    assert done.status_code == 201, done.text
    new = (await t.call("viewer", "GET", f"/adaptations/{done.json()['subject_id']}")).json()
    assert new["copy"] == {
        "posts": ["Six hill stations, two hours away.", "Book early for the rains."]
    }
    assert (new["version"], new["mode"], new["based_on_id"]) == (2, a["mode"], a["id"])

    # Rejecting the channel version closes the note left open.
    assert (await move_adaptation(t, "marketer", new, "in_qa")).status_code == 200
    rejected = await move_adaptation(t, "approver", new, "rejected", "Wrong angle")
    assert rejected.status_code == 200, rejected.text
    left = {n["id"]: n["status"] for n in (await notes(t, new))["notes"]}
    assert left[long["id"]] == "dismissed"


async def test_an_agent_run_may_apply_and_answer_but_not_write_or_settle_notes(
    t: Team, test_db: DbHandles
) -> None:
    master = await written(t, await approved_brief(t))
    first = await suggest(t, "approver", master, "body", "Five", "Six")
    agent = OrgContext(UUID(t.org), "agent", uuid4(), permissions=frozenset({"creative.write"}))
    async with tenant_session(agent, test_db.app_maker) as s:
        with pytest.raises(ProblemError) as refused:
            await svc.add(
                s,
                agent,
                UUID(t.brand),
                "master_content",
                UUID(master["id"]),
                field="body",
                kind="comment",
                body="Hello",
            )
        assert refused.value.code == "person_required"
        with pytest.raises(ProblemError) as refused:
            await svc.settle(s, agent, UUID(t.brand), UUID(first["id"]), "dismissed")
        assert refused.value.code == "person_required"
        answered = await svc.answer(s, agent, UUID(t.brand), UUID(first["id"]), "Five is right.")
        assert (answered.status, answered.replied_by_type) == ("answered", "agent")


async def test_another_organization_sees_and_touches_nothing(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    master = await written(t, await approved_brief(t))
    mine = await suggest(t, "approver", master, "body", "Five", "Six")

    other = await team(client, test_db)
    theirs = await written(other, await approved_brief(other))
    assert (await notes(other, theirs))["notes"] == []
    assert (
        await other.call(
            "owner", "GET", f"/draft-notes?subject_type=master_content&subject_id={master['id']}"
        )
    ).status_code == 404
    assert problem(await note(other, "owner", master, field="body", kind="comment", body="x")) == (
        404,
        "not_found",
    )
    assert problem(await apply(other, "owner", theirs, mine["id"])) == (404, "not_found")
    for path, body in (("reply", {"reply": "x"}), ("status", {"status": "dismissed"})):
        r = await other.call("owner", "POST", f"/draft-notes/{mine['id']}/{path}", body)
        assert r.status_code == 404, r.text
    # The stranger's token against the first organization's own paths.
    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(
        f"{t.base}/draft-notes?subject_type=master_content&subject_id={master['id']}",
        headers=auth(stranger),
    )
    assert r.status_code in (403, 404)
    assert (await notes(t, master))["open"] == 1
