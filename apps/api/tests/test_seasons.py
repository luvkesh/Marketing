"""Festivals and seasons (growth backlog EG.6): starter dates are data a person adds and
then changes or removes like any other (a removed one is not added again); for events in
the next 120 days ``season-plan@3`` says when to plan, brief and publish, and counts the
calendar entries already planned for it; other organizations never see the list."""

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from mos.seasons import service
from mos.seasons.models import SeasonEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team

TODAY = date(2027, 9, 1)


def event(starts: date, lead_days: int) -> SeasonEvent:
    return SeasonEvent(
        name="Diwali", kind="festival", starts_on=starts, ends_on=starts, lead_days=lead_days
    )


def test_plan_brief_and_publish_days_come_from_the_lead() -> None:
    diwali = event(date(2027, 10, 29), 60)
    plan = service.plan_for(diwali, TODAY)
    assert (plan.plan_from, plan.brief_by, plan.publish_by) == (
        date(2027, 8, 30),
        date(2027, 9, 29),
        date(2027, 10, 22),
    )
    assert plan.behind == "plan"  # planning should have started, nothing planned yet
    assert service.plan_for(diwali, TODAY, planned_entries=2).behind is None
    assert service.plan_for(diwali, date(2027, 10, 1)).behind == "brief"
    assert service.plan_for(diwali, date(2027, 10, 25)).behind == "publish"
    assert service.plan_for(diwali, date(2027, 8, 1)).behind is None
    # A short lead publishes the day before.
    short = service.plan_for(event(date(2027, 9, 20), 7), TODAY)
    assert short.publish_by == date(2027, 9, 19)
    # Bug t2-11: a one-day lead has the brief due by the first post, not on the day.
    one = service.plan_for(event(date(2027, 1, 21), 1), date(2027, 1, 1))
    assert (one.plan_from, one.brief_by, one.publish_by) == (
        date(2027, 1, 20),
        date(2027, 1, 20),
        date(2027, 1, 20),
    )
    assert one.brief_by <= one.publish_by


def test_an_event_is_named_only_as_whole_words() -> None:
    """Bug t2-3: "Holi" is not planned by a post about holiday deals."""
    assert not service.names("Holi", "Holiday deals on Rajasthan tours")
    assert not service.names("Id", "A new idea")
    assert service.names("Holi", "Holi colours in Jaipur!")
    assert service.names("Big winter sale", "The BIG  winter sale is coming")
    assert service.names("होली", "होली की शुभकामनाएं")
    assert not service.names("कपूर", "कपूरा होटल")


def test_the_starter_lists_are_data_with_the_2027_holidays() -> None:
    lists = service.starter_lists()
    holidays = {e["key"]: e for e in lists["india_holidays_2027"].events}
    assert holidays["diwali_2027"]["starts"] == date(2027, 10, 29)
    assert holidays["republic_day_2027"]["starts"] == date(2027, 1, 26)
    assert len(holidays) == 17
    seasons = lists["india_travel_seasons_2027"].events
    assert all(e["kind"] == "travel_season" and e["ends"] >= e["starts"] for e in seasons)
    # Bug t2-10: the year-end season under way in December 2026 and January's festivals.
    assert {"year_end_holidays_2026", "year_end_holidays_2027"} <= {e["key"] for e in seasons}
    restricted = {e["key"]: e for e in lists["india_restricted_holidays_2027"].events}
    assert restricted["makar_sankranti_2027"]["starts"] == date(2027, 1, 14)
    assert restricted["pongal_2027"]["starts"] == date(2027, 1, 15)
    keys = [e["key"] for found in lists.values() for e in found.events]
    assert len(keys) == len(set(keys))
    assert service.last_day(lists["india_travel_seasons_2027"]) == date(2028, 1, 2)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_starter_dates_can_be_changed_and_removed_and_stay_removed(t: Team) -> None:
    body = {"list": "india_holidays_2027"}
    assert problem(await t.call("viewer", "POST", "/season-events/starter", body)) == (
        403,
        "forbidden",
    )
    lists = {
        x["key"]: x for x in (await t.call("viewer", "GET", "/season-events/starter-lists")).json()
    }
    assert (lists["india_holidays_2027"]["events"], lists["india_holidays_2027"]["to_add"]) == (
        17,
        17,
    )
    added = await t.made("marketer", "POST", "/season-events/starter", body)
    assert added == {"added": 17}
    # Bug sweep (T1-24): once added, the list has nothing left to add.
    lists = {
        x["key"]: x for x in (await t.call("viewer", "GET", "/season-events/starter-lists")).json()
    }
    assert lists["india_holidays_2027"]["to_add"] == 0
    assert await t.made("marketer", "POST", "/season-events/starter", body) == {"added": 0}
    listed = (await t.call("viewer", "GET", "/season-events")).json()
    by_name = {e["name"]: e for e in listed}
    diwali, holi = by_name["Diwali"], by_name["Holi"]
    assert (diwali["starts_on"], diwali["source"]) == ("2027-10-29", "starter")

    moved = {"name": "Diwali", "kind": "festival", "starts_on": "2027-10-30", "lead_days": 45}
    changed = await t.made("marketer", "PUT", f"/season-events/{diwali['id']}", moved)
    assert (changed["starts_on"], changed["ends_on"], changed["lead_days"]) == (
        "2027-10-30",
        "2027-10-30",
        45,
    )
    removed = await t.made("marketer", "POST", f"/season-events/{holi['id']}/remove", {})
    assert removed["status"] == "removed"
    assert await t.made("marketer", "POST", "/season-events/starter", body) == {"added": 0}
    names = [e["name"] for e in (await t.call("viewer", "GET", "/season-events")).json()]
    assert "Holi" not in names
    again = await t.call("marketer", "PUT", f"/season-events/{holi['id']}", moved)
    assert problem(again) == (409, "event_removed")
    # Bug t2-4: the list says one was removed, the removed dates can be listed, and a
    # removed starter date can be restored with its note and starter source.
    lists = {
        x["key"]: x for x in (await t.call("viewer", "GET", "/season-events/starter-lists")).json()
    }
    assert (lists["india_holidays_2027"]["to_add"], lists["india_holidays_2027"]["removed"]) == (
        0,
        1,
    )
    everything = (await t.call("viewer", "GET", "/season-events?include_removed=true")).json()
    assert [e["status"] for e in everything if e["name"] == "Holi"] == ["removed"]
    viewer = await t.call("viewer", "POST", f"/season-events/{holi['id']}/restore", {})
    assert problem(viewer) == (403, "forbidden")
    back = await t.made("marketer", "POST", f"/season-events/{holi['id']}/restore", {})
    assert (back["status"], back["source"]) == ("active", "starter")
    lists = {
        x["key"]: x for x in (await t.call("viewer", "GET", "/season-events/starter-lists")).json()
    }
    assert lists["india_holidays_2027"]["removed"] == 0

    # Bug t2-16: the same name on the same day is listed once.
    twice = {"name": "Winter  SALE", "kind": "sale", "starts_on": "2027-01-10"}
    await t.made("marketer", "POST", "/season-events", {**twice, "name": "Winter sale"})
    assert problem(await t.call("marketer", "POST", "/season-events", twice)) == (
        409,
        "already_listed",
    )
    moved_holi = {"name": "holi", "kind": "festival", "starts_on": "2027-03-23"}
    assert problem(await t.call("marketer", "POST", "/season-events", moved_holi)) == (
        409,
        "already_listed",
    )

    bad = {"name": "Sale", "kind": "sale", "starts_on": "2027-05-10", "ends_on": "2027-05-01"}
    assert problem(await t.call("marketer", "POST", "/season-events", bad)) == (
        422,
        "ends_before_start",
    )
    unknown = await t.call("marketer", "POST", "/season-events/starter", {"list": "mars"})
    assert problem(unknown) == (422, "unknown_starter_list")


@pytest.mark.integration
async def test_upcoming_events_count_the_posts_planned_for_them(t: Team) -> None:
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    starts = today + timedelta(days=40)
    sale = {
        "name": "Big winter sale",
        "kind": "sale",
        "starts_on": starts.isoformat(),
        "ends_on": (starts + timedelta(days=3)).isoformat(),
        "lead_days": 30,
        "regions": ["in", "IN-KL"],
    }
    made = await t.made("marketer", "POST", "/season-events", sale)
    assert made["regions"] == ["IN", "IN-KL"]
    far = {**sale, "name": "Far away", "starts_on": (today + timedelta(days=200)).isoformat()}
    far["ends_on"] = far["starts_on"]
    await t.made("marketer", "POST", "/season-events", far)

    (upcoming,) = (await t.call("viewer", "GET", "/season-events/upcoming")).json()
    assert upcoming["event"]["id"] == made["id"]
    plan = upcoming["plan"]
    assert plan["plan_from"] == (starts - timedelta(days=30)).isoformat()
    assert plan["publish_by"] == (starts - timedelta(days=7)).isoformat()
    assert (plan["planned_entries"], plan["behind"], plan["rule"]) == (0, None, "season-plan@3")

    when = f"{(starts - timedelta(days=5)).isoformat()}T10:00:00"
    # Bug sweep (t6 #7): a post in the window that is about something else is not planned
    # for the event; one that names it is.
    other = await t.plan(topic="Hill-station guide", planned_local=when)
    assert other.status_code == 201, other.text
    (upcoming,) = (await t.call("viewer", "GET", "/season-events/upcoming")).json()
    assert upcoming["plan"]["planned_entries"] == 0
    planned = await t.plan(topic="The big winter sale is coming", planned_local=when)
    assert planned.status_code == 201, planned.text
    (upcoming,) = (await t.call("viewer", "GET", "/season-events/upcoming")).json()
    assert upcoming["plan"]["planned_entries"] == 1
    holiday = await t.plan(topic="Holiday deals on the big winter sales", planned_local=when)
    assert holiday.status_code == 201, holiday.text
    (upcoming,) = [
        u
        for u in (await t.call("viewer", "GET", "/season-events/upcoming")).json()
        if u["event"]["id"] == made["id"]
    ]
    assert upcoming["plan"]["planned_entries"] == 1
    # Bug t2-7: a post whose time has passed while still an idea will not go out, so it does
    # not count for the event (here one tomorrow, planned yesterday).
    soon = {
        "name": "Flash sale",
        "kind": "sale",
        "starts_on": (today + timedelta(days=1)).isoformat(),
    }
    await t.made("marketer", "POST", "/season-events", {**soon, "lead_days": 30})
    yesterday = f"{(today - timedelta(days=1)).isoformat()}T10:00:00"
    late = await t.plan(topic="Flash sale tomorrow", planned_local=yesterday)
    assert late.status_code == 201, late.text
    flash = [
        u
        for u in (await t.call("viewer", "GET", "/season-events/upcoming")).json()
        if u["event"]["name"] == "Flash sale"
    ]
    assert (flash[0]["plan"]["planned_entries"], flash[0]["plan"]["behind"]) == (0, "publish")


@pytest.mark.integration
async def test_other_organizations_never_see_the_list(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    mine = await t.made(
        "marketer",
        "POST",
        "/season-events",
        {"name": "Anniversary", "kind": "sale", "starts_on": "2027-06-01"},
    )
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", "/season-events")).json() == []
    assert problem(await other.call("owner", "GET", f"/season-events/{mine['id']}")) == (
        404,
        "not_found",
    )
    theirs = await other.call("owner", "POST", f"/season-events/{mine['id']}/remove", {})
    assert problem(theirs) == (404, "not_found")
    assert problem(await other.call("owner", "GET", f"/season-events/{uuid4()}")) == (
        404,
        "not_found",
    )
