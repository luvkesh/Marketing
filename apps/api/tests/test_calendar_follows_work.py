"""The calendar follows the work (round-two bugs t1-4, t2-3, t3-2, t4-6, t4-7): an entry moves
to in production when its brief is started and to ready when its post for the entry's own
channel is approved or scheduled, never backwards and never out of cancelled; and it moves
to its post's time when the post is scheduled or moved to another time. Each move is a
revision with its reason and an audit event."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.planning import api as planning
from mos.planning.models import CalendarEntry
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_channel_adaptations import adapt, move, stored_image
from tests.test_master_content import approved_brief, written
from tests.test_master_content import move as move_master
from tests.test_publications import approved_adaptation, connect, schedule

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def entry_of(t: Team, entry_id: str) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/calendar-entries/{entry_id}", None)


async def reasons(t: Team, entry_id: str) -> list[tuple[str, str | None]]:
    r = await t.call("viewer", "GET", f"/calendar-entries/{entry_id}/revisions")
    assert r.status_code == 200, r.text
    rows: list[dict[str, Any]] = r.json()
    return [(r["after"]["status"], r["reason"]) for r in rows]


async def test_the_entry_moves_forward_as_its_post_is_made(t: Team, test_db: DbHandles) -> None:
    brief = await approved_brief(t)
    entry_id = brief["calendar_entry_id"]
    assert (await entry_of(t, entry_id))["status"] == "in_production"

    a = await approved_adaptation(t, test_db)
    entry = await entry_of(t, a["calendar_entry_id"])
    assert entry["status"] == "ready"
    history = await reasons(t, a["calendar_entry_id"])
    assert history[0][0] == "planned"
    assert ("in_production", "Its brief was started in the Studio.") in history
    assert ("ready", "Its instagram version was approved.") in history

    # Scheduling a ready entry's post does not move it again (or back).
    version = entry["version"]
    assert (await schedule(t, a, None)).status_code == 201
    after = await entry_of(t, a["calendar_entry_id"])
    assert (after["status"], after["version"]) == ("ready", version)

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        events = (
            await s.scalars(
                select(AuditEvent.data)
                .where(
                    AuditEvent.action == "calendar.entry_status_changed",
                    AuditEvent.entity_id == UUID(a["calendar_entry_id"]),
                )
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert [e["status"] for e in events] == ["in_production", "ready"]


async def test_a_version_for_another_channel_does_not_finish_the_entry(
    t: Team, test_db: DbHandles
) -> None:
    m = await written(t, await approved_brief(t))
    assert (await move_master(t, "marketer", m, "in_qa")).status_code == 200
    master = (await move_master(t, "approver", m, "approved")).json()
    photo = await stored_image(t, test_db, 1080, 1080)
    body: dict[str, Any] = {"copy": {"text": "Cool hills"}, "asset_version_ids": [photo]}
    made = await adapt(t, master, channel="facebook", format="post", **body)
    assert made.status_code == 201, made.text
    a = made.json()
    assert (await move(t, "marketer", a, "in_qa")).status_code == 200
    assert (await move(t, "approver", a, "approved")).status_code == 200, a
    assert (await entry_of(t, a["calendar_entry_id"]))["status"] == "in_production"


async def test_never_backwards_never_a_cancelled_entry_never_without_a_person(
    t: Team, test_db: DbHandles
) -> None:
    made = await t.plan()
    assert made.status_code == 201, made.text
    e = made.json()
    person = OrgContext(UUID(t.org), "user", UUID(e["created_by_id"]), user_id=None)
    system = OrgContext(UUID(t.org), "system", None)

    async def status() -> str:
        async with tenant_session(system, test_db.app_maker) as s:
            row = await s.get(CalendarEntry, UUID(e["id"]))
            assert row is not None
            return row.status

    # A system job is named on no revision: the entry stays as it is.
    async with tenant_session(system, test_db.app_maker) as s:
        await planning.work_moved_on(s, system, UUID(e["id"]), "made", reason="x")
    assert await status() == "planned"

    async with tenant_session(person, test_db.app_maker) as s:
        await planning.work_moved_on(s, person, UUID(e["id"]), "made", reason="Approved.")
    assert await status() == "ready"
    async with tenant_session(person, test_db.app_maker) as s:
        await planning.work_moved_on(s, person, UUID(e["id"]), "started", reason="Again.")
    assert await status() == "ready"

    ready = await entry_of(t, e["id"])
    cancelled = await t.move(ready, "cancelled", "Dropped")
    assert cancelled.status_code == 200, cancelled.text
    async with tenant_session(person, test_db.app_maker) as s:
        await planning.work_moved_on(s, person, UUID(e["id"]), "started", reason="Late.")
    assert await status() == "cancelled"


async def test_the_entry_moves_to_its_post_s_new_time(t: Team, test_db: DbHandles) -> None:
    a = await approved_adaptation(t, test_db)
    made = await schedule(t, a, None)
    assert made.status_code == 201, made.text
    pub = made.json()
    assert (await entry_of(t, a["calendar_entry_id"]))["planned_local"] == "2027-01-05T10:00:00"

    path = f"/publications/{pub['id']}/reschedule"
    moved = await t.call("marketer", "POST", path, {"scheduled_at": "2027-01-03T18:30:00+05:30"})
    assert moved.status_code == 200, moved.text
    entry = await entry_of(t, a["calendar_entry_id"])
    assert entry["planned_local"] == "2027-01-03T18:30:00"
    assert (await reasons(t, a["calendar_entry_id"]))[-1][1] == "Its post was moved to this time."

    # Moved again: the entry follows again.
    again = await t.call("marketer", "POST", path, {"scheduled_at": "2027-01-04T09:00:00+05:30"})
    assert again.status_code == 200, again.text
    assert (await entry_of(t, a["calendar_entry_id"]))["planned_local"] == "2027-01-04T09:00:00"

    # Posts of the entry at two times (an account post and a hand post): it stays put.
    account = await connect(t, "simulated_instagram", "demo-ig")
    assert (await schedule(t, a, account)).status_code == 201
    stays = await t.call("marketer", "POST", path, {"scheduled_at": "2027-01-06T09:00:00+05:30"})
    assert stays.status_code == 200, stays.text
    assert (await entry_of(t, a["calendar_entry_id"]))["planned_local"] == "2027-01-04T09:00:00"


async def test_moving_the_entry_moves_its_post(t: Team, test_db: DbHandles) -> None:
    """Moving the entry on the calendar moves its scheduled post that still went out at the
    entry's time (phone hunt, not phone specific), with the post's own audit event."""
    a = await approved_adaptation(t, test_db)
    made = await schedule(t, a, None)
    assert made.status_code == 201, made.text
    pub = made.json()
    entry = await entry_of(t, a["calendar_entry_id"])
    edit = {
        "version": entry["version"],
        "planned_local": "2027-01-07T11:15:00",
        "reason": "The launch moved to Thursday.",
    }
    r = await t.call("marketer", "PATCH", f"/calendar-entries/{entry['id']}", edit)
    assert r.status_code == 200, r.text
    assert r.json()["planned_local"] == "2027-01-07T11:15:00"
    after = await t.made("viewer", "GET", f"/publications/{pub['id']}", None)
    assert after["scheduled_at"].startswith("2027-01-07T05:45:00")
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        kinds = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(pub["id"]))
                .order_by(AuditEvent.seq)
            )
        )
    assert kinds[-1] == "publishing.publication.rescheduled"


async def test_an_entry_whose_post_went_out_stays_on_that_day(t: Team, test_db: DbHandles) -> None:
    """Its post on the entry's channel already went out (posted by hand here): moving the
    entry is refused with the day it went out, so the calendar never shows "Posted" on a day
    nothing went out (r2-N1). Other changes still go through."""
    a = await approved_adaptation(t, test_db)
    made = await schedule(t, a, None)
    assert made.status_code == 201, made.text
    pub = made.json()
    posted = {"url": "https://www.instagram.com/p/C1a2b3c4d5e/"}
    r = await t.call("marketer", "POST", f"/publications/{pub['id']}/posted", posted)
    assert r.status_code == 200, r.text
    entry = await entry_of(t, a["calendar_entry_id"])
    edit = {
        "version": entry["version"],
        "planned_local": "2027-01-09T10:00:00",
        "reason": "Move it.",
    }
    refused = await t.call("marketer", "PATCH", f"/calendar-entries/{entry['id']}", edit)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "already_posted"
    day = datetime.fromisoformat(r.json()["published_at"]).astimezone(ZoneInfo("Asia/Kolkata"))
    assert f"already went out on {day.day} {day:%b %Y}" in refused.json()["title"]
    after = await entry_of(t, entry["id"])
    assert (after["planned_local"], after["version"]) == (entry["planned_local"], entry["version"])
    renamed = {"version": entry["version"], "topic": "A new name", "reason": "Clearer."}
    ok = await t.call("marketer", "PATCH", f"/calendar-entries/{entry['id']}", renamed)
    assert ok.status_code == 200, ok.text
