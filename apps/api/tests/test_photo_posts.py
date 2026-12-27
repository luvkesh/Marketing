"""A post from a picture (backlog S.4): a stored picture becomes a planned post whose
caption goes through the usual brief, content and post approvals, with the picture on the
post. Nothing is published and nobody approves their own work."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.creative import photo_posts
from mos.creative.models import AdaptationProduction, ContentProduction
from mos.measurement import registry
from mos.objectives.models import CATEGORIES
from tests.conftest import DbHandles
from tests.helpers import make_client, user_id_of
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, stored_image
from tests.test_channel_adaptations import move as move_post
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written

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


def body(t: Team, picture: str, **fields: Any) -> dict[str, Any]:
    return {
        "asset_version_id": picture,
        "about": "Mango pickle, 500 g jar",
        "channel": "instagram",
        "format": "post",
        "objective_id": t.objective,
        "planned_local": "2027-01-05T10:00:00",
        **fields,
    }


async def shown(t: Team, post: dict[str, Any]) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/photo-posts/{post['id']}", None)


async def proceed(t: Team, post: dict[str, Any], who: str = "marketer") -> Any:
    return await t.call(who, "POST", f"/photo-posts/{post['id']}/proceed")


async def stop(test_db: DbHandles, t: Team, model: Any, row_id: str) -> None:
    """The writer's workflow is not run here: the production stops and a person writes."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.scalar(select(model).where(model.id == UUID(row_id)))
        assert row is not None
        assert row.status == "requested"
        row.status, row.reason = "failed", "Written by a person in this test."
        row.finished_at = datetime.now(UTC)


async def test_a_picture_becomes_a_post_through_every_approval(t: Team, test_db: DbHandles) -> None:
    picture = await stored_image(t, test_db, 1080, 1080)
    start = body(t, picture, say="Fresh batch this week.")
    assert (await t.call("viewer", "POST", "/photo-posts", start)).status_code == 403
    assert (await t.call("approver", "POST", "/photo-posts", start)).status_code == 403
    post = await t.made("marketer", "POST", "/photo-posts", start)
    assert (post["stage"], post["next_step"], post["brief_status"]) == (
        "brief_review",
        None,
        "in_review",
    )
    assert (post["topic"], post["channel"], post["format"], post["asset_version_id"]) == (
        "Mango pickle, 500 g jar",
        "instagram",
        "post",
        picture,
    )
    entry = await t.made("viewer", "GET", f"/calendar-entries/{post['calendar_entry_id']}", None)
    assert (entry["channel"], entry["format"], entry["kpi_key"], entry["status"]) == (
        "instagram",
        "post",
        # A sales goal with no KPI target yet: its kind's KPI, sales (r1-03).
        "first_party_revenue",
        # Its brief was started, so the calendar shows it is being made.
        "in_production",
    )
    brief = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    assert brief["key_messages"] == ["Shows Mango pickle, 500 g jar"]
    assert "Fresh batch this week." in brief["notes"]
    assert problem(await proceed(t, post)) == (409, "waiting")

    # Whoever started it wrote the brief, so someone else decides.
    own = await move_brief(t, "marketer", {"id": post["brief_id"]}, "approved")
    assert own.status_code == 403
    approved = await move_brief(t, "approver", {"id": post["brief_id"]}, "approved")
    assert approved.status_code == 200, approved.text
    # Approved: the content is asked for at once, in the starter's name.
    now = await shown(t, post)
    assert now["stage"] == "content_writing"
    assert problem(await proceed(t, post)) == (409, "waiting")
    await stop(test_db, t, ContentProduction, now["production_id"])
    assert (await shown(t, post))["stage"] == "content_to_write"
    assert (await proceed(t, post, "viewer")).status_code == 403
    again = await proceed(t, post)
    assert again.status_code == 200, again.text
    assert again.json()["stage"] == "content_writing"
    await stop(test_db, t, ContentProduction, again.json()["production_id"])
    master = await written(t, approved.json())
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    assert (await shown(t, post))["stage"] == "content_review"
    assert (await move_master(t, "approver", master, "approved")).status_code == 200

    # The caption is asked for by itself, for the entry's format and with the picture.
    now = await shown(t, post)
    assert now["stage"] == "post_writing"
    async with tenant_session(system(t), test_db.app_maker) as s:
        asked = await s.get(AdaptationProduction, UUID(now["post_production_id"]))
        assert asked is not None
        assert [(x["channel"], x["format"], x["asset_version_ids"]) for x in asked.targets] == [
            ("instagram", "post", [picture])
        ]
    await stop(test_db, t, AdaptationProduction, now["post_production_id"])
    assert (await shown(t, post))["stage"] == "post_to_write"
    r = await adapt(
        t,
        master,
        channel="instagram",
        format="post",
        copy={"text": "Sun-ripened mango pickle, made in small batches."},
        asset_version_ids=[picture],
    )
    assert r.status_code == 201, r.text
    # A person's draft waits for them to send it: nobody is "writing" it.
    assert (await shown(t, post))["stage"] == "post_draft"
    assert (await move_post(t, "marketer", r.json(), "in_qa")).status_code == 200
    assert (await shown(t, post))["stage"] == "post_review"
    assert (await move_post(t, "approver", r.json(), "approved")).status_code == 200
    done = await shown(t, post)
    assert (done["stage"], done["next_step"], done["adaptation_status"]) == (
        "ready",
        None,
        "approved",
    )
    assert done["waiting"] == "The post is approved: schedule it in Publishing."
    assert problem(await proceed(t, post)) == (409, "waiting")

    listed = (await t.call("viewer", "GET", f"/photo-posts?asset_version_id={picture}")).json()
    assert [(p["id"], p["stage"]) for p in listed] == [(post["id"], "ready")]
    other = (await t.call("viewer", "GET", f"/photo-posts?asset_version_id={uuid4()}")).json()
    assert other == []
    async with tenant_session(system(t), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(post["id"]))
                .order_by(AuditEvent.seq)
            )
        )
    assert events == [
        "creative.photo_post_started",
        "creative.photo_post_proceeded",
        "creative.photo_post_proceeded",
        "creative.photo_post_proceeded",
    ]


def test_a_goal_without_a_target_judges_its_posts_by_its_kind_from_the_registry() -> None:
    """r1-03: one rule for a new post's KPI; the kind's KPI exists in the KPI registry."""
    reg = registry.registry()
    assert set(photo_posts.KIND_KPI) <= set(CATEGORIES)
    for kpi in (*photo_posts.KIND_KPI.values(), photo_posts.DEFAULT_KPI):
        assert kpi in reg, kpi
    assert photo_posts.kind_kpi("sales") == "first_party_revenue"
    assert photo_posts.kind_kpi("lead_generation") == "qualified_leads"
    assert photo_posts.kind_kpi("website_traffic") == "sessions"
    assert photo_posts.kind_kpi("brand_awareness") == "unique_reach"
    assert photo_posts.kind_kpi("other") == photo_posts.DEFAULT_KPI
    assert photo_posts.kind_kpi(None) == photo_posts.DEFAULT_KPI


async def test_the_post_is_judged_by_the_goals_kpi_and_its_brief_reads_for_people(
    t: Team, test_db: DbHandles
) -> None:
    """t5 B18: the post tracks what its goal tracks, and the brief a person reads is not an
    instruction to the AI."""
    target = {"kpi_key": "qualified_leads", "is_primary": True, "target_value": "10"}
    put = await t.call(
        "owner",
        "PUT",
        f"/objectives/{t.objective}/targets",
        {**target, "baseline_unavailable_reason": "new"},
    )
    assert put.status_code == 200, put.text
    picture = await stored_image(t, test_db, 1080, 1080)
    post = await t.made("marketer", "POST", "/photo-posts", body(t, picture, say="Fresh batch."))
    entry = await t.made("viewer", "GET", f"/calendar-entries/{post['calendar_entry_id']}", None)
    assert entry["kpi_key"] == "qualified_leads"
    brief = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    assert brief["notes"].startswith("A post that shows the brand's own picture of Mango pickle")
    assert "What to say: Fresh batch." in brief["notes"]
    for instruction in ("Write the caption", "do not describe", "the owner"):
        assert instruction not in brief["notes"]


async def test_what_is_refused(t: Team, test_db: DbHandles) -> None:
    square = await stored_image(t, test_db, 1080, 1080)
    assert problem(await t.call("marketer", "POST", "/photo-posts", body(t, str(uuid4())))) == (
        404,
        "not_found",
    )
    # No licence recorded: named before anything is planned.
    bare = await stored_image(t, test_db, 1080, 1080, licensed=False)
    r = await t.call("marketer", "POST", "/photo-posts", body(t, bare))
    assert problem(r) == (422, "picture_unfit")
    assert (
        "No right to use this picture is recorded: record it on its page in the Media library"
        in r.text
    )
    # A format that takes no picture.
    r = await t.call(
        "marketer", "POST", "/photo-posts", body(t, square, channel="youtube", format="short")
    )
    assert problem(r) == (422, "picture_unfit")
    r = await t.call("marketer", "POST", "/photo-posts", body(t, square, format="nope"))
    assert problem(r) == (422, "unknown_format")
    r = await t.call("marketer", "POST", "/photo-posts", body(t, square, objective_id=str(uuid4())))
    assert problem(r) == (422, "objective_not_found")
    r = await t.call("marketer", "POST", "/photo-posts", body(t, square, about="   "))
    assert problem(r) == (422, "about_required")
    # Nothing was planned by any refusal.
    assert (await t.call("viewer", "GET", "/photo-posts")).json() == []
    entries = (
        await t.call("viewer", "GET", "/calendar-entries?from=2027-01-01&to=2027-01-31")
    ).json()
    assert entries == []


async def test_a_cancelled_entry_stops_the_post_and_other_organizations_see_nothing(
    client: AsyncClient, t: Team, test_db: DbHandles
) -> None:
    picture = await stored_image(t, test_db, 1080, 1080)
    post = await t.made("marketer", "POST", "/photo-posts", body(t, picture))
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", f"/photo-posts/{post['id']}")).status_code == 404
    assert (
        await other.call("owner", "POST", f"/photo-posts/{post['id']}/proceed")
    ).status_code == 404
    assert (await other.call("owner", "GET", "/photo-posts")).json() == []
    # Another organization's picture is not found.
    r = await other.call("owner", "POST", "/photo-posts", body(other, picture))
    assert problem(r) == (404, "not_found")

    entry = await t.made("viewer", "GET", f"/calendar-entries/{post['calendar_entry_id']}", None)
    cancelled = await t.move(entry, "cancelled", "Not this week")
    assert cancelled.status_code == 200, cancelled.text
    now = await shown(t, post)
    assert (now["stage"], now["next_step"]) == ("cancelled", None)
    assert problem(await proceed(t, post)) == (409, "waiting")


async def narrow_to_no_brand(test_db: DbHandles, t: Team, who: str) -> None:
    """The owner took this brand away from ``who`` (as PATCH .../members does)."""
    user = await user_id_of(t.client, t.subs[who])
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE membership SET brand_ids = '{}' WHERE user_id = :u AND organization_id = :o"
            ),
            {"u": user, "o": UUID(t.org)},
        )


async def test_the_ai_team_stops_working_as_a_person_who_lost_the_brand(
    t: Team, test_db: DbHandles
) -> None:
    """t5-01: after an approval the next step runs as the starter only while they may still
    work on the brand; otherwise the post is held and waits for someone who can."""
    picture = await stored_image(t, test_db, 1080, 1080)
    post = await t.made("marketer", "POST", "/photo-posts", body(t, picture))
    await narrow_to_no_brand(test_db, t, "marketer")
    approved = await move_brief(t, "approver", {"id": post["brief_id"]}, "approved")
    assert approved.status_code == 200, approved.text
    now = await shown(t, post)
    assert (now["stage"], now["production_id"]) == ("content_to_write", None)
    async with tenant_session(system(t), test_db.app_maker) as s:
        held = await s.scalar(
            select(AuditEvent).where(
                AuditEvent.entity_id == UUID(post["id"]),
                AuditEvent.action == "creative.photo_post_held",
            )
        )
        made = await s.scalar(
            select(ContentProduction).where(ContentProduction.brief_id == UUID(post["brief_id"]))
        )
    assert held is not None
    assert held.data["code"] == "brand_access_lost"
    assert made is None
    # Someone who still works on the brand carries it on in their own name.
    again = await proceed(t, post, "owner")
    assert again.status_code == 200, again.text
    assert again.json()["stage"] == "content_writing"
