"""The AI-first Studio: inspirations a brief must cover, what the app caught, posts the AI
team makes step after step, and the AI tools the Studio works with. Nobody approves their
own work and nothing is published."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.creative import inspirations
from mos.creative.models import AdaptationProduction, ContentProduction
from mos.orchestration.content_production import _notes
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import stored_image
from tests.test_content_briefs import brief, entry
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written
from tests.test_photo_posts import narrow_to_no_brand

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def add(t: Team, who: str = "marketer", **fields: Any) -> Any:
    body = {"kind": "note", "source": "trend", "title": "A GTA 6 style meme", **fields}
    return await t.call(who, "POST", "/inspirations", body)


async def picture_asset(t: Team) -> str:
    r = await t.call(
        "owner",
        "POST",
        "/assets",
        {
            "title": "Their post",
            "tags": ["inspiration"],
            "filename": "theirs.jpg",
            "content_type": "image/jpeg",
            "size_bytes": 1,
        },
    )
    assert r.status_code == 201, r.text
    asset_id: str = r.json()["asset"]["id"]
    return asset_id


async def test_people_add_inspirations_as_notes_links_and_pictures(t: Team) -> None:
    note = await add(t, note="Big bold caption over a game-style scene.")
    assert note.status_code == 201, note.text
    assert (note.json()["source_label"], note.json()["status"]) == ("Something trending", "active")
    link = await add(
        t,
        kind="link",
        source="competitor",
        title="Their monsoon reel",
        url="https://example.com/reel/1",
    )
    assert link.status_code == 201, link.text
    asset = await picture_asset(t)
    pic = await add(t, kind="picture", source="other_industry", title="A bank's ad", asset_id=asset)
    assert pic.status_code == 201, pic.text

    assert (await add(t, "viewer")).status_code == 403
    assert (await add(t, "approver")).status_code == 403
    assert problem(await add(t, kind="link", source="competitor")) == (422, "url_required")
    assert problem(await add(t, kind="link", url="ftp://x")) == (422, "url_invalid")
    assert problem(await add(t, kind="picture")) == (422, "picture_required")
    assert problem(await add(t, asset_id=asset)) == (422, "picture_unexpected")
    assert problem(await add(t, kind="picture", asset_id=str(uuid4()))) == (404, "not_found")
    assert problem(await add(t, title="   ")) == (422, "title_required")
    assert problem(await add(t, source="caught")) == (422, "caught_ref_invalid")
    assert problem(await add(t, caught_ref=f"nope:{uuid4()}")) == (422, "caught_ref_invalid")

    listed = (await t.call("viewer", "GET", "/inspirations")).json()
    assert [i["title"] for i in listed] == [
        "A bank's ad",
        "Their monsoon reel",
        "A GTA 6 style meme",
    ]
    gone = await t.call("marketer", "DELETE", f"/inspirations/{link.json()['id']}")
    assert gone.status_code == 200, gone.text
    assert gone.json()["status"] == "removed"
    listed = (await t.call("viewer", "GET", "/inspirations")).json()
    assert [i["title"] for i in listed] == ["A bank's ad", "A GTA 6 style meme"]


async def test_a_caught_item_is_kept_once_and_the_app_lists_what_it_caught(t: Team) -> None:
    soon = (date.today() + timedelta(days=10)).isoformat()
    season = await t.made(
        "marketer",
        "POST",
        "/season-events",
        {"name": "Diwali", "kind": "festival", "starts_on": soon, "note": "Lights and sweets."},
    )
    caught = (await t.call("viewer", "GET", "/inspirations/caught")).json()
    assert [(c["ref"], c["kind"], c["title"], c["detail"]) for c in caught] == [
        (f"season:{season['id']}", "season", "Diwali", "Lights and sweets.")
    ]
    body = {"source": "caught", "caught_ref": caught[0]["ref"], "title": "Diwali"}
    first = await add(t, **body)
    assert first.status_code == 201, first.text
    again = await add(t, **body)
    assert again.status_code == 201
    assert again.json()["id"] == first.json()["id"]


async def test_a_brief_names_inspirations_and_the_writer_is_asked_to_cover_them(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    trend = (await add(t, note="Big bold caption over a game-style scene.")).json()
    link = (
        await add(
            t, kind="link", source="competitor", title="Their reel", url="https://example.com/r"
        )
    ).json()
    e = await entry(t)
    r = await brief(
        t,
        calendar_entry_id=e["id"],
        key_messages=["Book early"],
        inspiration_ids=[trend["id"], link["id"]],
    )
    assert r.status_code == 201, r.text
    assert r.json()["inspiration_ids"] == [trend["id"], link["id"]]
    assert problem(
        await t.call(
            "marketer", "PATCH", f"/briefs/{r.json()['id']}", {"inspiration_ids": [str(uuid4())]}
        )
    ) == (422, "inspiration_not_found")
    same = await t.call(
        "marketer",
        "PATCH",
        f"/briefs/{r.json()['id']}",
        {"inspiration_ids": [trend["id"], trend["id"]]},
    )
    assert problem(same) == (422, "duplicate_inspiration")
    other = await team(client, test_db)
    theirs = (await add(other)).json()
    r2 = await t.call(
        "marketer", "PATCH", f"/briefs/{r.json()['id']}", {"inspiration_ids": [theirs["id"]]}
    )
    assert problem(r2) == (422, "inspiration_not_found")

    async with tenant_session(system(t), test_db.app_maker) as s:
        covers = await inspirations.for_writer(s, [UUID(trend["id"]), UUID(link["id"])])
    assert covers is not None
    assert covers.splitlines()[1:] == [
        "- Something trending: A GTA 6 style meme. Take from it: Big bold caption over a "
        "game-style scene.",
        "- A competitor's post: Their reel (https://example.com/r). Take its idea and tone.",
    ]
    # The inspirations come first, so a long note never cuts them off.
    notes = _notes("x" * 5000, covers)
    assert notes is not None
    assert notes.startswith("Inspirations to cover.")
    assert len(notes) == 4000
    assert _notes(None, None) is None


async def stop(test_db: DbHandles, t: Team, model: Any, row_id: str) -> None:
    """The writer's workflow is not run here: the production stops and a person writes."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.scalar(select(model).where(model.id == UUID(row_id)))
        assert row is not None
        assert row.status == "requested"
        row.status, row.reason = "failed", "Written by a person in this test."
        row.finished_at = datetime.now(UTC)


async def shown(t: Team, post: dict[str, Any]) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/auto-posts/{post['id']}", None)


async def test_the_ai_team_carries_a_post_through_every_approval(
    t: Team, test_db: DbHandles
) -> None:
    trend = (await add(t)).json()
    e = await entry(t, brief="Five hill stations under three hours away.")
    start = {"calendar_entry_id": e["id"], "inspiration_ids": [trend["id"]], "say": "Book early"}
    assert (await t.call("viewer", "POST", "/auto-posts", start)).status_code == 403
    post = await t.made("marketer", "POST", "/auto-posts", start)
    assert (post["stage"], post["next_step"], post["brief_status"], post["topic"]) == (
        "brief_review",
        None,
        "in_review",
        "Monsoon hill-station guide",
    )
    assert post["waiting"] == "Approve the brief: your AI team then writes the post."
    assert [i["id"] for i in post["inspirations"]] == [trend["id"]]
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    assert (b["key_messages"], b["notes"], b["inspiration_ids"]) == (
        ["Book early"],
        "Five hill stations under three hours away.",
        [trend["id"]],
    )
    # The brief is due on the post's planned day, as the calendar shows it.
    assert b["due_on"] == e["planned_local"][:10]
    assert problem(await t.call("marketer", "POST", "/auto-posts", start)) == (
        409,
        "already_started",
    )
    # Whoever asked wrote the brief, so someone else decides.
    assert (await move_brief(t, "marketer", b, "approved")).status_code == 403
    approved = await move_brief(t, "approver", b, "approved")
    assert approved.status_code == 200, approved.text
    now = await shown(t, post)
    assert now["stage"] == "content_writing"
    async with tenant_session(system(t), test_db.app_maker) as s:
        made = await s.scalar(
            select(ContentProduction).where(ContentProduction.brief_id == UUID(b["id"]))
        )
        assert made is not None
        assert str(made.requested_by) == post["started_by"]
        production_id = str(made.id)
    await stop(test_db, t, ContentProduction, production_id)
    # The writer stopped without a version: the post says so instead of going quiet.
    stopped = await shown(t, post)
    assert stopped["stage"] == "content_to_write"
    assert stopped["waiting"].startswith("Your AI team could not finish writing the post")
    master = await written(t, approved.json())
    # A person's draft waits for them: the AI team is not "writing" it.
    drafted = await shown(t, post)
    assert drafted["stage"] == "content_draft"
    assert drafted["waiting"].startswith("A draft of the main version waits")
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    assert (await shown(t, post))["stage"] == "content_review"
    assert (await move_master(t, "approver", master, "approved")).status_code == 200
    # A carousel shows pictures: the AI team waits for a person to pick them.
    now = await shown(t, post)
    assert (now["stage"], now["headline"], now["needs_picture"]) == (
        "post_to_write",
        master["headline"],
        True,
    )
    assert now["waiting"].startswith("Pick the pictures")
    go = f"/auto-posts/{post['id']}/proceed"
    assert problem(await t.call("marketer", "POST", go)) == (422, "picture_needed")
    pictures = [await stored_image(t, test_db, 1080, 1080) for _ in range(2)]
    r = await t.call("marketer", "POST", go, {"asset_version_ids": pictures})
    assert r.status_code == 200, r.text
    now = r.json()
    assert (now["stage"], now["picture_ids"]) == ("post_writing", [])
    async with tenant_session(system(t), test_db.app_maker) as s:
        asked = await s.scalar(
            select(AdaptationProduction).where(
                AdaptationProduction.master_content_id == UUID(master["id"])
            )
        )
        assert asked is not None
        production_of_post = str(asked.id)
        assert [(x["channel"], x["format"], x["asset_version_ids"]) for x in asked.targets] == [
            ("instagram", "carousel", pictures)
        ]
        events = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(post["id"]))
                .order_by(AuditEvent.seq)
            )
        )
    assert events == [
        "creative.auto_post_started",
        "creative.auto_post_proceeded",
        "creative.auto_post_proceeded",
    ]
    listed = (await t.call("viewer", "GET", "/auto-posts")).json()
    assert [(p["id"], p["stage"]) for p in listed] == [(post["id"], "post_writing")]
    assert problem(await t.call("marketer", "POST", f"/auto-posts/{post['id']}/proceed")) == (
        409,
        "waiting",
    )
    # The social writer stops without a post: the pictures are asked for again, with why.
    await stop(test_db, t, AdaptationProduction, production_of_post)
    again = await shown(t, post)
    assert again["stage"] == "post_to_write"
    assert again["waiting"] == (
        "Your AI team could not finish the channel post last time. Pick the pictures and ask "
        "again, or make the channel version yourself from the main version."
    )


async def test_make_it_for_me_is_held_when_the_asker_lost_the_brand(
    t: Team, test_db: DbHandles
) -> None:
    """t5-01: the AI team does not keep working (and spending) in the name of a person the
    owner has since taken the brand away from."""
    e = await entry(t)
    post = await t.made("marketer", "POST", "/auto-posts", {"calendar_entry_id": e["id"]})
    await narrow_to_no_brand(test_db, t, "marketer")
    assert (await t.call("marketer", "GET", f"/auto-posts/{post['id']}")).status_code == 404
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    approved = await move_brief(t, "approver", b, "approved")
    assert approved.status_code == 200, approved.text
    assert (await shown(t, post))["stage"] == "content_to_write"
    async with tenant_session(system(t), test_db.app_maker) as s:
        made = await s.scalar(
            select(ContentProduction).where(ContentProduction.brief_id == UUID(b["id"]))
        )
        held = await s.scalar(
            select(AuditEvent).where(
                AuditEvent.entity_id == UUID(post["id"]),
                AuditEvent.action == "creative.auto_post_held",
            )
        )
    assert made is None
    assert held is not None
    assert held.data["code"] == "brand_access_lost"


async def test_a_brief_that_fails_its_checks_says_so_instead_of_asking_for_approval(
    t: Team,
) -> None:
    # A discount that is not an approved statement: the brief's checks stop it.
    e = await entry(t)
    start = {"calendar_entry_id": e["id"], "say": "20% off this week"}
    post = await t.made("marketer", "POST", "/auto-posts", start)
    assert (post["stage"], post["checks_failed"]) == ("brief_review", True)
    assert post["waiting"] == (
        "The checks found something to fix in the brief. Open it to see what."
    )
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    assert problem(await move_brief(t, "approver", b, "approved")) == (409, "qa_not_passed")
    # Back to draft, the number taken out, sent again: now it waits for a yes.
    assert (await move_brief(t, "marketer", b, "draft")).status_code == 200
    edit = await t.call(
        "marketer", "PATCH", f"/briefs/{b['id']}", {"key_messages": ["An offer this week"]}
    )
    assert edit.status_code == 200, edit.text
    assert (await move_brief(t, "marketer", b, "in_review")).status_code == 200
    now = await shown(t, post)
    assert (now["stage"], now["checks_failed"]) == ("brief_review", False)
    assert now["waiting"] == "Approve the brief: your AI team then writes the post."
    listed = (await t.call("viewer", "GET", "/auto-posts")).json()
    assert [p["checks_failed"] for p in listed] == [False]


async def test_what_is_refused_and_other_organizations_see_nothing(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    assert problem(
        await t.call("marketer", "POST", "/auto-posts", {"calendar_entry_id": str(uuid4())})
    ) == (404, "not_found")
    e = await entry(t)
    r = await brief(t, calendar_entry_id=e["id"], key_messages=["Book early"])
    assert r.status_code == 201
    assert problem(
        await t.call("marketer", "POST", "/auto-posts", {"calendar_entry_id": e["id"]})
    ) == (409, "brief_exists")
    fresh = await entry(t, topic="Pack for the rain")
    unknown = {"calendar_entry_id": fresh["id"], "inspiration_ids": [str(uuid4())]}
    assert problem(await t.call("marketer", "POST", "/auto-posts", unknown)) == (
        422,
        "inspiration_not_found",
    )
    # Nothing was kept by the refusal.
    assert (await t.call("viewer", "GET", "/auto-posts")).json() == []
    post = await t.made("marketer", "POST", "/auto-posts", {"calendar_entry_id": fresh["id"]})
    mine = (await add(t)).json()

    other = await team(client, test_db)
    assert (await other.call("owner", "GET", f"/auto-posts/{post['id']}")).status_code == 404
    assert (
        await other.call("owner", "POST", f"/auto-posts/{post['id']}/proceed")
    ).status_code == 404
    assert (await other.call("owner", "GET", "/auto-posts")).json() == []
    assert (await other.call("owner", "GET", "/inspirations")).json() == []
    assert (await other.call("owner", "DELETE", f"/inspirations/{mine['id']}")).status_code == 404
    r = await other.call("owner", "POST", "/auto-posts", {"calendar_entry_id": fresh["id"]})
    assert problem(r) == (404, "not_found")


async def test_the_ai_tools_are_shown_as_they_are_set_up(t: Team) -> None:
    tools = (await t.call("viewer", "GET", "/ai-tools")).json()
    by_key = {x["key"]: x for x in tools}
    # Tests run on the deterministic stand-ins.
    assert (by_key["claude"]["kind"], by_key["claude"]["state"]) == ("writing", "practice")
    assert (by_key["stability"]["kind"], by_key["stability"]["state"]) == ("pictures", "practice")
    assert by_key["luma"]["kind"] == "video"
    assert all(x["state"] in {"on", "practice", "off"} for x in tools)
    assert [x["kind"] for x in tools][:3] == ["writing", "pictures", "video"]
