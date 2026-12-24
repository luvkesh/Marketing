"""Campaign creator: a campaign of post series, every post planned on the Calendar with notes
for the AI writer. The days are worked out in code (weekly, daily, every few days, dates, a
post before each event); past times are left out and named; a follow-up series starts the day
after the one before; only people who may plan; one organization."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.planning import series as svc
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team

NOW = datetime(2027, 1, 1, 9, 0)  # a Friday


def part(story: str = "theme", **schedule: Any) -> svc.Part:
    return svc.Part(
        name="",
        story=story,
        theme="Foodie Friday",
        schedule=svc.Schedule(**schedule),
        channel="instagram",
        format="post",
    )


def days(p: svc.PartPlan) -> list[date]:
    return [x.planned_local.date() for x in p.posts]


def test_foodie_friday_is_eight_fridays_in_a_row() -> None:
    (p,) = svc.plan([part(kind="weekly", weekdays=[4], count=8)], NOW)
    assert days(p) == [date(2027, 1, 1) + timedelta(weeks=w) for w in range(8)]
    assert {x.planned_local.time() for x in p.posts} == {time(11, 0)}
    assert [x.topic for x in p.posts][:2] == ["Foodie Friday: 1 of 8", "Foodie Friday: 2 of 8"]
    # Each post knows its place and what came before, so the AI writer does not repeat itself.
    assert p.posts[2].brief.startswith('Post 3 of 8 in the series "Part 1" (a theme).')
    assert "Earlier posts in the series: Foodie Friday: 1 of 8; Foodie Friday: 2 of 8." in (
        p.posts[2].brief
    )
    assert p.left_out == []


def test_repeating_schedules_stop_at_a_count_or_an_end_day() -> None:
    (p,) = svc.plan([part(kind="weekly", weekdays=[0, 3], every=2, count=4)], NOW)
    # Mondays and Thursdays of every other week, counted from the first week.
    assert days(p) == [date(2027, 1, 11), date(2027, 1, 14), date(2027, 1, 25), date(2027, 1, 28)]
    (p,) = svc.plan([part(kind="every_n_days", every=3, end_date=date(2027, 1, 10))], NOW)
    assert days(p) == [date(2027, 1, 1), date(2027, 1, 4), date(2027, 1, 7), date(2027, 1, 10)]
    (p,) = svc.plan([part(kind="daily", start_date=date(2027, 2, 1), count=3)], NOW)
    assert days(p) == [date(2027, 2, 1), date(2027, 2, 2), date(2027, 2, 3)]
    with pytest.raises(ProblemError) as e:
        svc.plan([part(kind="daily")], NOW)
    assert e.value.code == "count_or_end_needed"
    with pytest.raises(ProblemError) as e:
        svc.plan([part(kind="weekly", count=3)], NOW)
    assert e.value.code == "weekdays_needed"


def test_past_times_are_left_out_and_named() -> None:
    # A repeating schedule asked for 3 posts gives 3: today's time has passed, so from tomorrow.
    (p,) = svc.plan([part(kind="daily", count=3, post_time=time(8, 0))], NOW)
    assert days(p) == [date(2027, 1, 2), date(2027, 1, 3), date(2027, 1, 4)]
    assert p.left_out == []
    # Chosen dates in the past are left out and named.
    (p,) = svc.plan([part(kind="dates", dates=[date(2026, 12, 1), date(2027, 1, 5)])], NOW)
    assert days(p) == [date(2027, 1, 5)]
    assert p.left_out == ["Part 1: 1 post on a time already past."]
    with pytest.raises(ProblemError) as e:
        svc.plan([part(kind="dates", dates=[date(2026, 12, 1)])], NOW)
    assert e.value.code == "no_posts"


def test_a_post_goes_out_before_each_match() -> None:
    matches = [
        svc.Event("MI vs CSK", datetime(2027, 3, 28, 19, 30)),
        svc.Event("MI vs RCB", datetime(2027, 3, 21, 15, 30)),
        svc.Event("Last year's final", datetime(2026, 5, 30, 19, 30)),
    ]
    (p,) = svc.plan([part("before_events", kind="events", events=matches, lead_hours=4)], NOW)
    assert [(x.planned_local, x.event) for x in p.posts] == [
        (datetime(2027, 3, 21, 11, 30), "MI vs RCB"),
        (datetime(2027, 3, 28, 15, 30), "MI vs CSK"),
    ]
    assert p.posts[0].topic == "Foodie Friday: before MI vs RCB"
    assert "4 hours before MI vs RCB (21 Mar, 15:30)" in p.posts[0].brief
    assert "marks belong to their owners" in p.posts[0].brief
    assert p.left_out == ["Part 1: 1 post on a time already past."]
    with pytest.raises(ProblemError) as e:
        svc.plan([part("before_events", kind="weekly", weekdays=[4], count=2)], NOW)
    assert e.value.code == "events_needed"


def test_the_lead_before_an_event_is_real_hours_across_a_clock_change() -> None:
    # New York clocks go forward at 02:00 on 14 Mar 2027 and back at 02:00 on 7 Nov 2027.
    ny = ZoneInfo("America/New_York")
    matches = [
        svc.Event("Spring match", datetime(2027, 3, 14, 4, 0)),
        svc.Event("Autumn match", datetime(2027, 11, 7, 4, 0)),
    ]
    (p,) = svc.plan(
        [part("before_events", kind="events", events=matches, lead_hours=3)], NOW, tz=ny
    )
    # 3 real hours before 04:00 EDT is 00:00 EST. 3 real hours before 04:00 EST is the
    # second 01:00 (EST, fold=1), not the first one (EDT), which is 4 hours before.
    gaps = [
        (
            datetime(2027, m, d, 4, 0, tzinfo=ny).astimezone(UTC)
            - x.planned_local.replace(tzinfo=ny).astimezone(UTC)
        )
        for x, (m, d) in zip(p.posts, [(3, 14), (11, 7)], strict=True)
    ]
    assert gaps == [timedelta(hours=3), timedelta(hours=3)]
    assert p.posts[0].planned_local == datetime(2027, 3, 14, 0, 0)
    assert "3 hours before Spring match (14 Mar, 04:00)" in p.posts[0].brief
    assert "3 hours before Autumn match (07 Nov, 04:00)" in p.posts[1].brief


def test_a_reveal_builds_up_and_its_explainers_follow_the_day_after() -> None:
    reveal = part("build_up", kind="daily", start_date=date(2027, 2, 1), count=5)
    reveal.theme = "The new masala burger"
    explain = part("explainer", kind="every_n_days", every=2, count=7)
    explain.theme = "The new masala burger"
    explain.ideas = ["", "The spice blend"]
    one, two = svc.plan([reveal, explain], NOW)
    assert [x.topic for x in one.posts] == [
        "The new masala burger: something is coming",
        "The new masala burger: clue 1 of 3",
        "The new masala burger: clue 2 of 3",
        "The new masala burger: clue 3 of 3",
        "The new masala burger: the reveal",
    ]
    assert "Do not name or show it yet" in one.posts[0].brief
    # Seven explainers over two weeks, from the day after the reveal.
    assert days(two)[0] == date(2027, 2, 6)
    assert days(two)[-1] == date(2027, 2, 18)
    assert two.posts[0].topic == "The new masala burger: what it is"
    assert two.posts[1].topic == "The new masala burger: The spice blend"
    assert "This post's idea: The spice blend." in two.posts[1].brief
    assert two.posts[-1].topic == "The new masala burger: recap"
    with pytest.raises(ProblemError) as e:
        svc.plan([part("build_up", kind="daily", count=1)], NOW)
    assert e.value.code == "build_up_too_short"


def test_limits() -> None:
    (p,) = svc.plan([part(kind="daily", count=svc.MAX_POSTS)], NOW)
    assert len(p.posts) == svc.MAX_POSTS
    (p,) = svc.plan([part(kind="daily", end_date=date(2027, 12, 31))], NOW)
    assert len(p.posts) == svc.MAX_POSTS
    assert p.left_out == [
        f"Part 1: posts after the first {svc.MAX_POSTS}; add another series for those."
    ]
    with pytest.raises(ProblemError) as e:
        svc.plan([part(kind="daily", count=1)] * (svc.MAX_PARTS + 1), NOW)
    assert e.value.code == "too_many_series"
    bad = part(kind="daily", count=1)
    bad.format = "thread"
    with pytest.raises(ProblemError) as e:
        svc.plan([bad], NOW)
    assert e.value.code == "format_not_for_channel"


def test_a_first_series_on_a_later_campaign_starts_on_its_first_day() -> None:
    later = date(2027, 12, 25)
    (p,) = svc.plan([part(kind="weekly", weekdays=[4], count=2)], NOW, from_day=later)
    assert days(p) == [date(2027, 12, 31), date(2028, 1, 7)]
    # A campaign whose first day has passed: from today.
    (p,) = svc.plan([part(kind="daily", count=1)], NOW, from_day=date(2026, 12, 1))
    assert days(p) == [date(2027, 1, 1)]
    # The series before it wins over the campaign's first day.
    (p,) = svc.plan([part(kind="daily", count=1)], NOW, date(2028, 1, 9), from_day=later)
    assert days(p) == [date(2028, 1, 10)]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def _today() -> date:
    return datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()


def body(t: Team, **extra: Any) -> dict[str, Any]:
    start = _today() + timedelta(days=10)
    return {
        "name": "Foodie Friday",
        "campaign_type": "promotion",
        "objective_id": t.objective,
        "kpi_key": "engaged_sessions",
        "parts": [
            {
                "story": "theme",
                "theme": "Foodie Friday",
                "notes": "A dish of the week from the kitchen.",
                "schedule": {
                    "kind": "weekly",
                    "start_date": str(start),
                    "weekdays": [4],
                    "count": 8,
                    "post_time": "12:30",
                },
                "channel": "instagram",
                "format": "post",
            }
        ],
        **extra,
    }


@pytest.mark.integration
async def test_the_creator_plans_a_campaign_and_every_post(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    assert (await t.call("viewer", "POST", "/campaign-series/preview", body(t))).status_code == 403

    shown = await t.made("marketer", "POST", "/campaign-series/preview", body(t))
    assert shown["timezone"] == "Asia/Kolkata"
    assert shown["post_count"] == 8
    fridays = [p["planned_local"] for p in shown["parts"][0]["posts"]]
    assert all(datetime.fromisoformat(x).weekday() == 4 for x in fridays)
    assert all(x.endswith("T12:30:00") for x in fridays)
    # A preview plans nothing.
    assert (await t.call("marketer", "GET", "/campaigns")).json() == []

    made = await t.made("marketer", "POST", "/campaign-series", body(t))
    campaign = made["campaign"]
    assert made["posts_planned"] == 8
    assert made["left_out"] == []
    assert campaign["status"] == "planned"
    assert campaign["start_date"] == fridays[0][:10]
    assert campaign["end_date"] == fridays[-1][:10]
    assert campaign["objective_ids"] == [t.objective]
    (series,) = made["series"]
    assert series["part"] == 1
    assert series["post_count"] == 8
    assert series["schedule"]["weekdays"] == [4]
    assert [p["number"] for p in series["posts"]] == list(range(1, 9))
    entry = await t.made("marketer", "GET", f"/calendar-entries/{series['posts'][0]['id']}", None)
    assert entry["status"] == "planned"
    assert entry["campaign_id"] == campaign["id"]
    assert "A dish of the week from the kitchen." in entry["brief"]

    listed = (await t.call("viewer", "GET", f"/campaigns/{campaign['id']}/series")).json()
    assert [s["id"] for s in listed] == [series["id"]]
    # Bug t5-7: a list page reads every campaign's series in one call, in the order asked.
    bare = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "Bare", "campaign_type": "seasonal", "start_date": "2027-01-01"},
    )
    batch = await t.call(
        "viewer",
        "GET",
        f"/campaign-series?campaign_id={bare['id']}&campaign_id={campaign['id']}",
    )
    assert batch.status_code == 200, batch.text
    assert [(b["campaign_id"], [x["id"] for x in b["series"]]) for b in batch.json()] == [
        (bare["id"], []),
        (campaign["id"], [series["id"]]),
    ]
    page = (await t.call("viewer", "GET", "/campaigns?limit=1&offset=1")).json()
    assert len(page) == 1

    # A follow-up starts the day after the last post and moves the campaign's end day out.
    follow = {
        "part": {
            "name": "Explainers",
            "story": "explainer",
            "theme": "Our kitchen",
            "schedule": {"kind": "every_n_days", "every": 2, "count": 7},
            "channel": "instagram",
            "format": "reel",
        }
    }
    assert (
        await t.call("viewer", "POST", f"/campaigns/{campaign['id']}/series", follow)
    ).status_code == 403
    more = await t.made("marketer", "POST", f"/campaigns/{campaign['id']}/series", follow)
    (second,) = more["series"]
    assert second["part"] == 2
    assert more["posts_planned"] == 7
    first_day = date.fromisoformat(second["posts"][0]["planned_at"][:10])
    assert first_day == date.fromisoformat(fridays[-1][:10]) + timedelta(days=1)
    assert more["campaign"]["end_date"] == str(first_day + timedelta(days=12))
    # The end day moving is a note of its own, not something "left out".
    assert not any("now ends on" in line for line in more["left_out"])
    end = first_day + timedelta(days=12)
    assert more["notes"] == [f"The campaign now ends on {end.day} {end:%b %Y}, with its last post."]

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent).where(AuditEvent.action == "campaign.series_planned")
            )
        )
    assert sorted(e.data["posts_planned"] for e in events) == [7, 8]


@pytest.mark.integration
async def test_the_creator_checks_its_links(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    r = await t.call("marketer", "POST", "/campaign-series", body(t, kpi_key="not_a_kpi"))
    assert r.status_code == 422
    past = body(t)
    past["parts"][0]["schedule"] = {"kind": "dates", "dates": ["2020-01-03"]}
    assert problem(await t.call("marketer", "POST", "/campaign-series", past)) == (
        422,
        "no_posts",
    )
    assert (await t.call("marketer", "GET", "/campaigns")).json() == []


@pytest.mark.integration
async def test_another_organization_sees_no_series(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    other = await team(client, test_db)
    made = await t.made("marketer", "POST", "/campaign-series", body(t))
    cid = made["campaign"]["id"]
    # The other organization's people, on their own brand and on this one.
    for base in (other.base, t.base):
        for method, path, payload in (
            ("GET", f"/campaigns/{cid}/series", None),
            ("POST", f"/campaigns/{cid}/series/preview", {"part": body(t)["parts"][0]}),
        ):
            r = await client.request(
                method, f"{base}{path}", json=payload, headers=auth(other.subs["marketer"])
            )
            assert r.status_code in (403, 404), r.text
    # A batch read on its own brand finds nothing of another organization's campaign.
    r = await client.get(
        f"{other.base}/campaign-series?campaign_id={cid}", headers=auth(other.subs["marketer"])
    )
    assert r.status_code == 200, r.text
    assert r.json() == [{"campaign_id": cid, "series": []}]


@pytest.mark.integration
async def test_a_series_on_a_campaign_that_starts_later_starts_with_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    start = _today() + timedelta(days=40)
    campaign = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Later",
            "campaign_type": "promotion",
            "start_date": str(start),
            "end_date": str(start + timedelta(days=30)),
            "objective_ids": [t.objective],
            "kpi_keys": ["engaged_sessions"],
        },
    )
    follow = {
        "part": {
            "story": "theme",
            "theme": "Kitchen secrets",
            "schedule": {"kind": "daily", "count": 3},
            "channel": "instagram",
            "format": "post",
        }
    }
    shown = await t.made("marketer", "POST", f"/campaigns/{campaign['id']}/series/preview", follow)
    first = shown["parts"][0]["posts"][0]["planned_local"][:10]
    assert first == str(start)
    made = await t.made("marketer", "POST", f"/campaigns/{campaign['id']}/series", follow)
    assert made["posts_planned"] == 3
    assert made["series"][0]["posts"][0]["planned_at"][:10] == str(start)
    # A first day before the campaign's is refused in the preview, naming both days.
    early: dict[str, Any] = {
        **follow,
        "part": {**follow["part"], "schedule": {"kind": "daily", "count": 1}},
    }
    early["part"]["schedule"]["start_date"] = str(start - timedelta(days=5))
    r = await t.call("marketer", "POST", f"/campaigns/{campaign['id']}/series/preview", early)
    assert problem(r) == (422, "outside_campaign_dates")
    assert f"{start.day} {start:%b %Y}" in r.json()["title"]
