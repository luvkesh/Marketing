"""Reuse what worked: a post that went out becomes a new planned entry with a draft brief
taken from the old one. Nothing is sent; what no longer holds is left out and named; one
new post per old post at a time; only people who may plan and write; one organization."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.publishing.models import Publication
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, stored_image
from tests.test_channel_adaptations import move as move_adaptation
from tests.test_content_briefs import claim, entry, ready
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written
from tests.test_publish_engine import attempt, scheduled

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def ok(r: Any) -> dict[str, Any]:
    assert r.status_code in (200, 201), r.text
    out: dict[str, Any] = r.json()
    return out


async def approved_post_content(t: Team, test_db: DbHandles, **brief_fields: Any) -> dict[str, Any]:
    """An approved Instagram post for a planned entry (on 5 January 2027 unless `planned_local`)."""
    keys = ("campaign_id", "planned_local")
    e = await entry(t, **{k: brief_fields.pop(k) for k in keys if k in brief_fields})
    b = await ok(await move_brief(t, "approver", await ready(t, e, **brief_fields), "approved"))
    m = await written(t, b)
    await ok(await move_master(t, "marketer", m, "in_qa"))
    m = await ok(await move_master(t, "approver", m, "approved"))
    photo = await stored_image(t, test_db, 1080, 1080)
    a = await ok(await adapt(t, m, copy={"text": "Cool hills"}, asset_version_ids=[photo]))
    await ok(await move_adaptation(t, "marketer", a, "in_qa"))
    return await ok(await move_adaptation(t, "approver", a, "approved")) | {"brief": b}


async def reuse(t: Team, who: str, pub: dict[str, Any], **body: Any) -> Any:
    return await t.call(who, "POST", f"/publications/{pub['id']}/reuse", body)


async def test_a_post_that_went_out_becomes_a_planned_entry_with_a_draft_brief(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    # Every day here counts from today in the brand's time zone, so the test holds on any date
    # (it broke once a week from today reached the fixed January 2027 campaign): the campaign
    # starts two months ahead, well past the default "a week from today".
    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()
    start = today + timedelta(days=60)

    def day(n: int) -> str:
        return str(start + timedelta(days=n))

    campaign = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Monsoon",
            "campaign_type": "seasonal",
            "start_date": day(0),
            "end_date": day(30),
            "objective_ids": [t.objective],
            "kpi_keys": ["engaged_sessions"],
        },
    )
    lasting = await claim(t, "Flights from 2,999 rupees")
    ending = await claim(t, "Free meals until 10 January", valid_to=day(9))
    a = await approved_post_content(
        t,
        test_db,
        campaign_id=campaign["id"],
        planned_local=f"{day(4)}T10:00:00",
        cta="Plan your trip",
        claim_ids=[lasting, ending],
        notes="Keep it light.",
    )
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}", adaptation=a)

    # Not out yet: there is nothing that worked to reuse.
    assert problem(await reuse(t, "marketer", pub)) == (409, "post_not_out")
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"

    # Planning and writing are both needed; nobody else may.
    assert (await reuse(t, "viewer", pub)).status_code == 403
    assert (await reuse(t, "approver", pub)).status_code == 403
    # From tomorrow, in the brand's time zone.
    assert problem(await reuse(t, "marketer", pub, planned_on=str(today))) == (422, "day_not_ahead")
    far = str(today + timedelta(days=366))
    assert problem(await reuse(t, "marketer", pub, planned_on=far)) == (422, "day_not_ahead")

    made = await ok(await reuse(t, "marketer", pub, planned_on=day(19)))
    assert made["publication_id"] == pub["id"]
    # One of the two claims ends before the new day: it is left out and said so.
    assert made["left_out"] == ["1 claim: it is no longer approved, or expires before the new day."]
    new_entry = await t.made(
        "viewer", "GET", f"/calendar-entries/{made['calendar_entry_id']}", None
    )
    # Its draft brief is started with it, so the entry is in production (the calendar follows
    # the work: round-two bug t1-4).
    assert (new_entry["status"], new_entry["channel"], new_entry["format"]) == (
        "in_production",
        "instagram",
        "post",
    )
    assert new_entry["campaign_id"] == campaign["id"]
    assert new_entry["objective_id"] == t.objective
    assert new_entry["topic"] == a["brief"]["topic"]
    assert new_entry["planned_local"].startswith(f"{day(19)}T")
    assert new_entry["id"] != a["brief"]["calendar_entry_id"]
    brief = await t.made("viewer", "GET", f"/briefs/{made['brief_id']}", None)
    assert (brief["status"], brief["version"]) == ("draft", 1)
    assert brief["calendar_entry_id"] == new_entry["id"]
    assert brief["key_messages"] == ["Book early"]
    assert brief["cta"] == "Plan your trip"
    assert brief["claim_ids"] == [lasting]
    assert brief["notes"].startswith("A new post like the Instagram post that went out on ")
    assert brief["notes"].endswith("\n\nKeep it light.")
    # Nothing was sent: the old post is the brand's only publication.
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert list(await session.scalars(select(Publication.id))) == [UUID(pub["id"])]
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "publishing.post_reused")
                .order_by(AuditEvent.seq)
            )
        )
        assert [e.data["brief_id"] for e in events] == [made["brief_id"]]
        # The record of what was made from what never changes.
        with pytest.raises(DBAPIError):
            await session.execute(text("UPDATE post_reuse SET left_out = '[]'"))

    # One new post per old post while it is still planned ahead.
    again = await reuse(t, "marketer", pub, planned_on=day(21))
    assert problem(again) == (409, "already_planned")
    assert again.json()["detail"]["brief_id"] == made["brief_id"]

    # Once that one is cancelled, another may be made. With no day given it is a week from
    # today, which the campaign's dates do not include: the campaign is left out, by name.
    r = await t.call(
        "marketer",
        "POST",
        f"/calendar-entries/{new_entry['id']}/status",
        {"version": new_entry["version"], "status": "cancelled", "reason": "Changed our mind"},
    )
    assert r.status_code == 200, r.text
    second = await ok(await reuse(t, "owner", pub))
    assert second["left_out"] == ["The campaign “Monsoon”: its dates do not include the new day."]
    entry2 = await t.made("viewer", "GET", f"/calendar-entries/{second['calendar_entry_id']}", None)
    assert entry2["campaign_id"] is None
    assert entry2["planned_local"].startswith(str(today + timedelta(days=7)))
    brief2 = await t.made("viewer", "GET", f"/briefs/{second['brief_id']}", None)
    assert brief2["claim_ids"] == [lasting, ending]

    # The list of posts doing better than usual names the new post planned from each.
    r = await t.call("marketer", "POST", "/hero-posts/refresh")
    assert r.status_code == 200, r.text
    assert [p["reuse"]["brief_id"] for p in r.json()] == [second["brief_id"]]

    # Another organization cannot make a post from this one.
    other = await team(client, test_db)
    assert (await reuse(other, "owner", pub)).status_code == 404
    r = await client.post(
        f"/api/v1/orgs/{other.org}/brands/{t.brand}/publications/{pub['id']}/reuse",
        json={},
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404


async def test_a_post_for_a_goal_no_longer_worked_on_is_not_made_again(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t = await team(client, test_db)
    a = await approved_post_content(t, test_db)
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}", adaptation=a)
    assert (await attempt(t, test_db, s3_store, pub)).status == "published"
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await session.execute(
            text("UPDATE business_objective SET status = 'archived' WHERE id = :id"),
            {"id": t.objective},
        )
    assert problem(await reuse(t, "marketer", pub)) == (409, "goal_not_active")
