"""Lead Hunter part 3 (backlog L.3.1): free call times worked out in code from the brand's
hours, a lead's booking page with no sign-in, one call per start time, the lead moved to
"Call booked" and back when the call is cancelled, kept apart by organization."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.alerts.models import Alert
from mos.audit.models import AuditEvent
from mos.community.whatsapp import CONTACT
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.leads import api as leads_api
from mos.leads import booking
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_lead_hunter import comment_like, system
from tests.test_publications import connect
from tests.test_whatsapp_inbox import inbox_of, read


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


KOLKATA = ZoneInfo("Asia/Kolkata")
LONDON = ZoneInfo("Europe/London")


def times(**over: Any) -> booking.Times:
    base: dict[str, Any] = {
        "taking": True,
        "title": "A call",
        "where": "We call you.",
        "call_minutes": 30,
        "gap_minutes": 15,
        "days_ahead": 1,
        "notice_hours": 0,
        "hours": {d: [] for d in booking.WEEKDAYS},
        "saved": True,
    }
    base.update(over)
    return booking.Times(**base)


def test_free_times_step_by_call_and_gap_inside_each_span() -> None:
    # Monday 1 March 2027, 08:00 in Kolkata.
    now = datetime(2027, 3, 1, 8, tzinfo=KOLKATA).astimezone(UTC)
    hours = {**{d: [] for d in booking.WEEKDAYS}, "1": [["10:00", "11:40"]]}
    free = booking.free_times(times(hours=hours, days_ahead=0), KOLKATA, [], now)
    local = [f.astimezone(KOLKATA).strftime("%H:%M") for f in free]
    # 10:00, 10:45 and 11:30 would end at 12:00, after 11:40.
    assert local == ["10:00", "10:45"]
    assert all(f.tzinfo == UTC for f in free)


def test_free_times_keep_notice_and_the_gap_around_booked_calls() -> None:
    now = datetime(2027, 3, 1, 9, 50, tzinfo=KOLKATA).astimezone(UTC)
    hours = {**{d: [] for d in booking.WEEKDAYS}, "1": [["10:00", "13:00"]]}
    booked_start = datetime(2027, 3, 1, 11, 30, tzinfo=KOLKATA).astimezone(UTC)
    booked = [(booked_start, booked_start + timedelta(minutes=30))]
    free = booking.free_times(
        times(hours=hours, days_ahead=0, notice_hours=1), KOLKATA, booked, now
    )
    local = [f.astimezone(KOLKATA).strftime("%H:%M") for f in free]
    # 10:00 and 10:45 are inside the notice; 11:30 is booked, and 12:15 starts after its
    # gap (12:00 + 15 minutes).
    assert local == ["12:15"]


def test_a_local_time_the_clock_skips_is_not_offered() -> None:
    # Clocks go forward in London at 01:00 on Sunday 28 March 2027.
    now = datetime(2027, 3, 27, 12, tzinfo=UTC)
    hours = {**{d: [] for d in booking.WEEKDAYS}, "7": [["00:30", "02:30"]]}
    free = booking.free_times(
        times(hours=hours, call_minutes=30, gap_minutes=0, days_ahead=2), LONDON, [], now
    )
    clocks = [f.astimezone(LONDON).strftime("%H:%M") for f in free]
    assert "01:00" not in clocks
    assert "01:30" not in clocks
    assert clocks[0] == "00:30"
    assert "02:00" in clocks


@pytest.mark.parametrize(
    "hours",
    [
        {"8": [["09:00", "10:00"]]},
        {"1": [["10:00", "09:00"]]},
        {"1": [["09:00", "11:00"], ["10:30", "12:00"]]},
        {"1": [["09:02", "10:00"]]},
        {"1": [["9:00", "10:00"]]},
    ],
)
def test_bad_hours_are_refused(hours: dict[str, Any]) -> None:
    with pytest.raises(ProblemError) as caught:
        booking.check_hours(hours)
    assert caught.value.code == "invalid_hours"


async def a_lead(t: Team) -> dict[str, Any]:
    walk_in = await t.made("marketer", "POST", "/contacts", {"email": "meera@example.com"})
    return await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": walk_in["id"]})


EVERY_DAY = {d: [["00:00", "23:55"]] for d in booking.WEEKDAYS}


@pytest.mark.integration
async def test_a_lead_books_a_call_on_their_page(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    start = await t.made("owner", "GET", "/lead-hunter/booking-times", None)
    assert start["saved"] is False
    assert start["taking"] is False
    lead = await a_lead(t)
    link = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}/booking", None)
    page = "/api/v1/book/" + link["url"].rsplit("/", 1)[1]
    # Not taking calls yet: the page says nothing.
    assert (await client.get(page)).status_code == 404
    r = await t.call("marketer", "PUT", "/lead-hunter/booking-times", {"taking": True, "hours": {}})
    assert problem(r) == (422, "no_hours")
    saved = await t.made(
        "marketer",
        "PUT",
        "/lead-hunter/booking-times",
        {"taking": True, "hours": EVERY_DAY, "notice_hours": 0, "days_ahead": 2},
    )
    assert saved["saved"] is True
    assert saved["call_minutes"] == 30
    # A viewer cannot change the hours.
    assert (await t.call("viewer", "PUT", "/lead-hunter/booking-times", {})).status_code == 403

    listed = await t.made("marketer", "GET", "/lead-hunter/leads", None)
    assert [x["booking_url"] for x in listed["leads"]] == [link["url"]]
    shown = (await client.get(page)).json()
    assert shown["name"] == lead["display_name"]
    assert shown["booked"] is None
    first, second = shown["free"][0], shown["free"][1]
    body = {"starts_at": first, "name": "Meera", "phone": "+91 98100 00000", "note": "Goa"}
    r = await client.post(page, json={**body, "phone": None})
    assert r.status_code == 422
    assert r.json()["code"] == "reach_required"
    r = await client.post(page, json={**body, "starts_at": "2020-01-01T10:00:00+00:00"})
    assert r.status_code == 409
    assert r.json()["code"] == "time_taken"
    booked = (await client.post(page, json=body)).json()
    assert booked["booked"]["starts_at"] == first
    assert first not in booked["free"]

    detail = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}", None)
    assert detail["stage"] == "booked"
    assert "Booked a call" in detail["stage_reason"]
    assert detail["next_call_at"] is not None
    calls = (await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}/booking", None))[
        "bookings"
    ]
    assert [(c["status"], c["via"], c["phone"]) for c in calls] == [
        ("booked", "page", "+91 98100 00000")
    ]

    # Booking again moves the call; the first time is free once more.
    moved = (await client.post(page, json={**body, "starts_at": second})).json()
    assert moved["booked"]["starts_at"] == second
    assert first in moved["free"]

    week = {"from": first, "to": (datetime.fromisoformat(first) + timedelta(days=7)).isoformat()}
    r = await t.client.get(
        f"{t.base}/lead-hunter/bookings", params=week, headers=auth(t.subs["marketer"])
    )
    calls_week = r.json()
    assert [(c["starts_at"], c["lead_name"]) for c in calls_week["calls"]] == [
        (second, lead["display_name"])
    ]
    r = await t.client.get(
        f"{t.base}/lead-hunter/bookings",
        params={**week, "cancelled": "true"},
        headers=auth(t.subs["marketer"]),
    )
    assert len(r.json()["calls"]) == 2
    r = await t.client.get(
        f"{t.base}/lead-hunter/bookings",
        params={"from": week["to"], "to": week["from"]},
        headers=auth(t.subs["marketer"]),
    )
    assert problem(r) == (422, "invalid_range")

    # Another lead cannot take a booked time.
    other = await t.made("marketer", "POST", "/contacts", {"email": "ravi@example.com"})
    other_lead = await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": other["id"]})
    r = await t.call(
        "marketer",
        "POST",
        f"/lead-hunter/leads/{other_lead['id']}/bookings",
        {"starts_at": second, "name": "Ravi", "email": "ravi@example.com"},
    )
    assert problem(r) == (409, "time_taken")

    calls = (await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}/booking", None))[
        "bookings"
    ]
    live = next(c for c in calls if c["status"] == "booked")
    cancelled = await t.made(
        "marketer", "POST", f"/lead-hunter/bookings/{live['id']}/cancel", {"reason": "Ill"}
    )
    assert cancelled["status"] == "cancelled"
    r = await t.call("marketer", "POST", f"/lead-hunter/bookings/{live['id']}/cancel", {})
    assert problem(r) == (409, "not_booked")
    detail = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}", None)
    assert detail["stage"] != "booked"

    async with tenant_session(system(t), test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.organization_id == UUID(t.org),
                    AuditEvent.action.like("lead_booking.%"),
                )
            )
        )
        told = await session.scalar(
            select(Alert).where(
                Alert.organization_id == UUID(t.org), Alert.kind == "lead_call_booked"
            )
        )
    assert actions.count("lead_booking.booked") == 2
    assert "lead_booking.cancelled" in actions
    assert told is not None


@pytest.mark.integration
async def test_bookings_stay_in_their_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    other = await team(client, test_db)
    lead = await a_lead(t)
    await t.made("owner", "PUT", "/lead-hunter/booking-times", {"taking": True, "hours": EVERY_DAY})
    path = f"/lead-hunter/leads/{lead['id']}/booking"
    assert (await other.call("owner", "GET", path)).status_code == 404
    link = await t.made("marketer", "GET", path, None)
    token = link["url"].rsplit("/", 1)[1]
    free = (await client.get(f"/api/v1/book/{token}")).json()["free"]
    r = await other.call(
        "owner",
        "POST",
        f"/lead-hunter/leads/{lead['id']}/bookings",
        {"starts_at": free[0], "name": "X", "email": "x@example.com"},
    )
    assert r.status_code == 404
    mine = await t.made(
        "marketer",
        "POST",
        f"/lead-hunter/leads/{lead['id']}/bookings",
        {"starts_at": free[0], "name": "Meera", "email": "meera@example.com"},
    )
    assert mine["via"] == "team"
    r = await other.call("owner", "POST", f"/lead-hunter/bookings/{mine['id']}/cancel", {})
    assert r.status_code == 404
    # The other organization's hours are its own.
    assert (await other.made("owner", "GET", "/lead-hunter/booking-times", None))["saved"] is False
    # A token changed by one letter is not ours.
    bad = ("A" if token[0] != "A" else "B") + token[1:]
    assert (await client.get(f"/api/v1/book/{bad}")).status_code == 404


@pytest.mark.integration
async def test_a_reply_may_offer_the_booking_link_to_a_lead_still_deciding(
    t: Team, test_db: DbHandles
) -> None:
    lead = await a_lead(t)
    author = f"{CONTACT}{lead['contact_id']}"

    async def offered() -> str | None:
        async with tenant_session(system(t), test_db.app_maker) as session:
            return await leads_api.booking_link_for(
                session, UUID(t.brand), channel="whatsapp", author_ref=author
            )

    # Not taking calls: nothing to offer.
    assert await offered() is None
    await t.made("owner", "PUT", "/lead-hunter/booking-times", {"taking": True, "hours": EVERY_DAY})
    link = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}/booking", None)
    assert await offered() == link["url"]
    # Someone else, or a lead who is lost: nothing.
    async with tenant_session(system(t), test_db.app_maker) as session:
        stranger = await leads_api.booking_link_for(
            session, UUID(t.brand), channel="instagram", author_ref="ig-nobody"
        )
    assert stranger is None
    await t.made("marketer", "PATCH", f"/lead-hunter/leads/{lead['id']}", {"stage": "lost"})
    assert await offered() is None


@pytest.mark.integration
async def test_erasing_a_person_leaves_nothing_of_them_in_lead_hunter(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    like = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    await comment_like(
        t, test_db, like, channel="instagram", author="ig-meera", text="How much for 2 people?"
    )
    await t.made("marketer", "POST", "/lead-hunter/hunts", None)
    in_realm = f"/lead-hunter/leads?realm={like['data_realm']}"
    leads = {
        x["display_name"]: x for x in (await t.made("marketer", "GET", in_realm, None))["leads"]
    }
    meera, asha = leads["Meera"], leads["Asha"]
    await t.made(
        "marketer", "PATCH", f"/lead-hunter/leads/{meera['id']}", {"note": "Lives in Pune"}
    )
    await t.made(
        "marketer",
        "PUT",
        "/lead-hunter/booking-times",
        {"taking": True, "hours": EVERY_DAY, "notice_hours": 0, "days_ahead": 2},
    )
    link = await t.made("marketer", "GET", f"/lead-hunter/leads/{meera['id']}/booking", None)
    page = "/api/v1/book/" + link["url"].rsplit("/", 1)[1]
    free = (await client.get(page)).json()["free"][0]
    body = {"starts_at": free, "name": "Meera Iyer", "phone": "+91 98100 00000"}
    assert (await client.post(page, json=body)).status_code in (200, 201)

    async with tenant_session(system(t), test_db.app_maker) as session:
        kept = await leads_api.person_record(
            session, UUID(t.brand), channel="instagram", author_ref="ig-meera"
        )
    # The proof copy, taken first, has everything and is plain JSON.
    assert json.loads(json.dumps(kept)) == kept
    (record,) = kept["leads"]
    assert (record["name"], record["note"]) == ("Meera", "Lives in Pune")
    assert record["signals"][0]["excerpt"] == "How much for 2 people?"
    assert [(c["status"], c["name"], c["phone"]) for c in record["calls"]] == [
        ("booked", "Meera Iyer", "+91 98100 00000")
    ]
    async with tenant_session(system(t), test_db.app_maker) as session:
        erased = await leads_api.erase_person(
            session, system(t), UUID(t.brand), channel="instagram", author_ref="ig-meera"
        )
    assert erased == 1

    after = {x["id"]: x for x in (await t.made("marketer", "GET", in_realm, None))["leads"]}
    gone = after[meera["id"]]
    assert (gone["display_name"], gone["last_excerpt"]) == ("Erased", None)
    detail = await t.made("marketer", "GET", f"/lead-hunter/leads/{meera['id']}", None)
    assert detail["note"] is None
    assert all(s["excerpt"] is None for s in detail["recent_signals"])
    calls = (await t.made("marketer", "GET", f"/lead-hunter/leads/{meera['id']}/booking", None))[
        "bookings"
    ]
    assert [(c["status"], c["name"], c["phone"], c["email"]) for c in calls] == [
        ("cancelled", "Erased", "", None)
    ]
    # Someone else is untouched, and the time is free again.
    assert after[asha["id"]]["display_name"] == "Asha"
    async with tenant_session(system(t), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "lead.erased")
                .order_by(AuditEvent.seq)
            )
        )
        assert [e.entity_id for e in events] == [UUID(meera["id"])]
        # Nothing left to match: a second erase finds no one.
        again = await leads_api.erase_person(
            session, system(t), UUID(t.brand), channel="instagram", author_ref="ig-meera"
        )
        assert again == 0
        # Read again after the erase: only the blanked lead is left, under its new reference.
        assert (
            await leads_api.person_record(
                session, UUID(t.brand), channel="instagram", author_ref="ig-meera"
            )
        )["leads"] == []
