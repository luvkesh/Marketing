"""Reuse what worked: a campaign made again on new dates with its posts planned again.
Nothing is sent; what no longer holds is left out and named; never twice on the same day;
only people who may plan; one organization."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.planning import repeat as repeats
from mos.planning.models import Campaign
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team


def test_the_default_dates_are_the_old_ones_in_a_later_year() -> None:
    assert repeats.next_start(date(2025, 10, 20), date(2026, 12, 19)) == date(2027, 10, 20)
    # Always a later year than the old one, even for a campaign still ahead.
    assert repeats.next_start(date(2027, 1, 1), date(2026, 12, 19)) == date(2028, 1, 1)
    assert repeats.next_start(date(2026, 12, 19), date(2026, 12, 19)) == date(2027, 12, 19)
    assert repeats.next_start(date(2024, 2, 29), date(2024, 3, 1)) == date(2025, 2, 28)


def test_a_weekly_campaign_keeps_its_weekdays() -> None:
    # Fri 25 Dec 2026: a year on is a Saturday, so the nearest Friday, 24 Dec 2027.
    moved = repeats.next_start(date(2026, 12, 25), date(2026, 12, 22), keep_weekday=True)
    assert (moved, moved.weekday()) == (date(2027, 12, 24), 4)
    # Still after today: a week later when the nearest weekday is not.
    moved = repeats.next_start(date(2025, 12, 25), date(2026, 12, 24), keep_weekday=True)
    assert moved == date(2026, 12, 31)
    assert repeats.whole_weeks(timedelta(days=365)) == timedelta(days=371)
    assert repeats.whole_weeks(timedelta(days=364)) == timedelta(days=364)


def test_the_new_name_says_the_year_or_again() -> None:
    old = Campaign(name="Diwali offers (2026)", start_date=date(2026, 10, 20))
    assert repeats.new_name(old, date(2027, 10, 20)) == "Diwali offers (2027)"
    assert repeats.new_name(old, date(2026, 12, 1)) == "Diwali offers (again)"
    long = Campaign(name="x" * 200, start_date=date(2026, 1, 1))
    assert len(repeats.new_name(long, date(2027, 1, 1))) == 200


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def repeat(t: Team, who: str, campaign: dict[str, Any], **body: Any) -> Any:
    return await t.call(who, "POST", f"/campaigns/{campaign['id']}/repeat", body)


@pytest.mark.integration
async def test_a_campaign_is_made_again_with_its_posts_on_the_new_dates(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    fading = await t.made(
        "owner",
        "POST",
        "/objectives",
        {
            "name": "Awareness",
            "category": "brand_awareness",
            "priority": 2,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
        },
    )
    old = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Monsoon",
            "campaign_type": "seasonal",
            "description": "Hill stations in the rains.",
            "start_date": "2027-01-01",
            "end_date": "2027-01-31",
            "objective_ids": [t.objective, fading["id"]],
            "kpi_keys": ["engaged_sessions"],
        },
    )
    await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Monsoon week 1",
            "campaign_type": "promotion",
            "start_date": "2027-01-01",
            "end_date": "2027-01-07",
            "parent_id": old["id"],
        },
    )
    kept = (await t.plan(campaign_id=old["id"], brief="Five hill stations.")).json()
    await t.plan(
        campaign_id=old["id"],
        topic="Brand film",
        objective_id=fading["id"],
        planned_local="2027-01-12T18:30:00",
    )
    dropped = (await t.plan(campaign_id=old["id"], topic="Dropped")).json()
    assert (await t.move(dropped, "cancelled", "No budget")).status_code == 200
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await session.execute(
            text("UPDATE business_objective SET status = 'archived' WHERE id = :id"),
            {"id": fading["id"]},
        )

    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()
    start = today + timedelta(days=30)
    assert (await repeat(t, "viewer", old)).status_code == 403
    assert problem(await repeat(t, "marketer", old, start_date=str(today))) == (
        422,
        "day_not_ahead",
    )

    r = await repeat(t, "marketer", old, start_date=str(start))
    assert r.status_code == 201, r.text
    made = r.json()
    new = made["campaign"]
    assert new["name"] == ("Monsoon (again)" if start.year == 2027 else f"Monsoon ({start.year})")
    assert (new["status"], new["campaign_type"], new["parent_id"]) == ("planned", "seasonal", None)
    assert new["description"] == "Hill stations in the rains."
    assert (new["start_date"], new["end_date"]) == (str(start), str(start + timedelta(days=30)))
    assert new["repeated_from_id"] == old["id"]
    assert new["objective_ids"] == [t.objective]
    assert new["kpi_keys"] == ["engaged_sessions"]
    assert made["posts_planned"] == 1
    assert made["left_out"] == [
        "The goal “Awareness”: it is archived.",
        "1 sub-campaign: repeat it separately.",
        "1 post: the goal or number behind it is no longer in use.",
    ]
    r = await t.call(
        "viewer",
        "GET",
        f"/calendar-entries?from={start}&to={start + timedelta(days=30)}&campaign_id={new['id']}",
    )
    (again,) = r.json()
    # Four days after the start, at the same time of day, planned and not yet briefed.
    assert again["planned_local"] == f"{start + timedelta(days=4)}T10:00:00"
    assert (again["topic"], again["brief"], again["status"]) == (
        kept["topic"],
        "Five hill stations.",
        "planned",
    )
    assert (again["channel"], again["format"]) == (kept["channel"], kept["format"])
    assert again["id"] != kept["id"]
    # The old campaign and its entries are as they were.
    assert (await t.made("viewer", "GET", f"/campaigns/{old['id']}", None))["status"] == "planned"

    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "campaign.repeated")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(e.data["from_campaign_id"], e.data["posts_planned"]) for e in events] == [
        (old["id"], 1)
    ]

    # Not twice on the same day; another day, or without its posts, is fine.
    twice = await repeat(t, "marketer", old, start_date=str(start))
    assert problem(twice) == (409, "already_repeated")
    assert twice.json()["detail"]["campaign_id"] == new["id"]
    later = await repeat(
        t, "owner", old, start_date=str(start + timedelta(days=60)), with_posts=False
    )
    assert later.status_code == 201, later.text
    assert later.json()["posts_planned"] == 0
    # With no day: the old dates in a later year.
    default = await repeat(t, "marketer", old, with_posts=False)
    assert default.status_code == 201, default.text
    assert default.json()["campaign"]["start_date"] == str(
        repeats.next_start(date(2027, 1, 1), today)
    )
    # A campaign far ahead: the same dates next year are past the limit, so it asks for a day.
    far_start = today + timedelta(days=500)
    far = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Far ahead",
            "campaign_type": "seasonal",
            "start_date": str(far_start),
            "end_date": str(far_start + timedelta(days=5)),
        },
    )
    assert problem(await repeat(t, "marketer", far, with_posts=False)) == (
        422,
        "repeat_start_needed",
    )

    # Another organization cannot repeat it.
    other = await team(client, test_db)
    assert (await repeat(other, "owner", old)).status_code == 404
    r = await client.post(
        f"/api/v1/orgs/{other.org}/brands/{t.brand}/campaigns/{old['id']}/repeat",
        json={},
        headers=auth(other.subs["owner"]),
    )
    assert r.status_code == 404


@pytest.mark.integration
async def test_a_weekly_series_is_repeated_on_its_weekdays_with_its_series(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Kolkata")).date()
    body = {
        "name": "Foodie Friday",
        "campaign_type": "promotion",
        "objective_id": t.objective,
        "kpi_key": "engaged_sessions",
        "parts": [
            {
                "name": "Foodie Friday",
                "story": "theme",
                "theme": "Foodie Friday",
                "schedule": {
                    "kind": "weekly",
                    "start_date": str(today + timedelta(days=10)),
                    "weekdays": [4],
                    "count": 4,
                    "post_time": "12:00",
                },
                "channel": "instagram",
                "format": "post",
            }
        ],
    }
    old = (await t.made("marketer", "POST", "/campaign-series", body))["campaign"]
    for start in (None, today + timedelta(days=60)):
        made = await repeat(t, "marketer", old, **({"start_date": str(start)} if start else {}))
        assert made.status_code == 201, made.text
        new = made.json()["campaign"]
        assert made.json()["posts_planned"] == 4
        listed: Any = await t.made("viewer", "GET", f"/campaigns/{new['id']}/series", None)
        series: dict[str, Any] = listed[0]
        assert (series["name"], series["part"], series["post_count"]) == ("Foodie Friday", 1, 4)
        assert [p["number"] for p in series["posts"]] == [1, 2, 3, 4]
        local = [
            datetime.fromisoformat(p["planned_at"]).astimezone(ZoneInfo("Asia/Kolkata"))
            for p in series["posts"]
        ]
        assert {d.weekday() for d in local} == {4}
        # The schedule moved by whole weeks, so it says the same days of the week.
        assert series["schedule"]["weekdays"] == [4]
        if start is None:
            assert date.fromisoformat(new["start_date"]).weekday() == 4
