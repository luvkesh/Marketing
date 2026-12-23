"""Best time to post (``best_time@1``): the hour a brand's own verified posts did best at,
only when the numbers can carry it; otherwise no suggestion and the reason. Never a
general rule, never demo and live mixed, never another organization's posts."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.measurement import post_timing
from mos.measurement.post_timing import TimedPost, best_hour
from mos.measurement.posts import latest_numbers
from mos.publishing.models import Publication
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, user_id_of
from tests.hero_seed import verified_posts
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation
from tests.test_publish_engine import TOKENS

TODAY = date(2027, 1, 20)


def posts(*groups: tuple[int, list[str]]) -> list[TimedPost]:
    return [TimedPost(hour, Decimal(v)) for hour, values in groups for v in values]


def test_the_hour_with_the_highest_median_is_suggested_with_what_it_rests_on() -> None:
    found = best_hour(
        "instagram",
        "live",
        posts(
            (9, ["1.0", "2.0", "3.0", "2.0"]),
            (18, ["4.0", "5.0", "9.0", "4.5"]),
            (13, ["2.5", "3.5", "3.0", "3.0"]),
            # Two posts at 21:00 are too few to judge that hour, however well they did.
            (21, ["30.0", "40.0"]),
        ),
        today=TODAY,
    )
    assert (found.hour, found.reason, found.posts, found.hour_posts) == (18, None, 14, 4)
    assert found.window == (TODAY - timedelta(days=180), TODAY)
    rate = found.hour_rate
    assert (rate.kpi, rate.version, rate.value, rate.unit) == (
        "er_impressions",
        1,
        "4.75",
        "percent",
    )
    assert (rate.classification, rate.rows, rate.data_realm) == ("calculated", 4, "live")
    assert rate.context == {
        "method": "best_time@1",
        "statistic": "median",
        "channel": "instagram",
        "over": "posts sent 18:00 to 18:59",
    }
    assert rate.notes == [post_timing.CAVEAT]
    # Every hour for the chart of the day; the thin hour has a count but no median.
    assert [(h.hour, h.posts, h.rate.value) for h in found.hours] == [
        (9, 4, "2.00"),
        (13, 4, "3.00"),
        (18, 4, "4.75"),
        (21, 2, None),
    ]
    assert found.hours[3].rate.reason == (
        "Only 2 posts went out at this time; an hour is judged from 3."
    )
    # The comparison is every other post, the two at 21:00 included.
    assert (found.other_rate.value, found.other_rate.rows) == ("3.00", 10)


def test_too_few_posts_or_too_few_times_give_no_suggestion_and_say_why() -> None:
    few = best_hour(
        "facebook", "live", posts((9, ["1", "2", "3"]), (18, ["4", "5", "6"])), today=TODAY
    )
    assert (few.hour, few.posts, few.needed) == (None, 6, 12)
    assert few.reason == (
        "Only 6 of your posts here from the last 180 days have results yet. A suggestion "
        "needs 12, so the time is your call for now."
    )
    assert (few.hour_rate.status, few.hour_rate.value) == ("unavailable", None)
    assert few.hour_rate.classification == "unavailable"
    assert few.hour_rate.reason == few.reason
    # What there is so far still shows on the chart.
    assert [(h.hour, h.posts, h.rate.value) for h in few.hours] == [(9, 3, "2.00"), (18, 3, "5.00")]
    none = best_hour("x", "live", [], today=TODAY)
    assert str(none.reason).startswith("None of your posts here")
    one = best_hour("x", "live", posts((9, ["1"])), today=TODAY)
    assert str(one.reason).startswith("Only 1 of your posts here")
    assert " has results yet" in str(one.reason)
    # Posts left out for being too new are named as such, not as having no results.
    new = best_hour("x", "live", posts((9, ["1"] * 3)), today=TODAY, too_new=5)
    assert new.reason == (
        "5 of your posts here are too new to count: they went out less than 2 days ago and "
        "their numbers are still arriving. Only 3 of your older posts here from the last "
        "180 days have results. A suggestion needs 12, so the time is your call for now."
    )
    assert "1 of your posts here is too new" in str(
        best_hour("x", "live", [], today=TODAY, too_new=1).reason
    )
    # Twelve posts, all at 10:00: nothing to compare the hour with.
    same = best_hour("linkedin", "live", posts((10, ["1"] * 12)), today=TODAY)
    assert same.hour is None
    assert "too few different times" in str(same.reason)
    # Spread over many hours with fewer than three in any but one: the same answer.
    thin = best_hour(
        "linkedin",
        "live",
        posts((10, ["1"] * 4), *[(h, ["9", "9"]) for h in (11, 12, 13, 14)]),
        today=TODAY,
    )
    assert thin.hour is None


def test_no_hour_is_suggested_when_none_does_better_than_the_rest() -> None:
    flat = best_hour("youtube", "live", posts((9, ["2"] * 6), (18, ["2"] * 6)), today=TODAY)
    assert flat.hour is None
    assert str(flat.reason).startswith("No time of day stands out")
    # Equal medians: more posts behind an hour wins, then the earlier hour.
    tie = best_hour(
        "youtube",
        "live",
        posts((20, ["5"] * 3), (8, ["5"] * 4), (7, ["5"] * 4), (12, ["1"] * 9)),
        today=TODAY,
    )
    assert tie.hour == 7


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def best_times(t: Team, who: str = "marketer") -> dict[str, Any]:
    r = await t.call(who, "GET", "/publishing/best-times")
    assert r.status_code == 200, r.text
    return {b["channel"]: b for b in r.json()}


@pytest.mark.integration
async def test_a_brand_with_no_posts_gets_no_suggestion_on_any_channel(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t: Team = await team(client, test_db)
    found = await best_times(t, "viewer")
    assert list(found) == ["instagram", "facebook", "linkedin", "x", "youtube"]
    for b in found.values():
        assert (b["status"], b["hour"], b["time"], b["posts"], b["needed"]) == (
            "not_enough",
            None,
            None,
            0,
            12,
        )
        assert b["basis"] == "own_results"
        assert b["reason"].startswith("None of your posts here")
        assert b["hour_rate"]["status"] == "unavailable"


@pytest.mark.integration
async def test_the_suggestion_comes_from_the_brands_own_verified_posts_in_brand_time(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t: Team = await team(client, test_db)
    a = await approved_adaptation(t, test_db)
    owner = await user_id_of(client, t.subs["owner"])
    made = await verified_posts(
        test_db.app_maker,
        s3_store,
        TOKENS,
        UUID(t.org),
        UUID(t.brand),
        owner,
        UUID(a["id"]),
        at_least=13,
        most=13,
    )
    assert len(made) == 13
    # Just published: every post's numbers are still arriving, so none counts yet.
    fresh = await best_times(t)
    assert (fresh["instagram"]["status"], fresh["instagram"]["posts"]) == ("not_enough", 0)
    # The reason says they are too new, not that they have no results.
    assert fresh["instagram"]["reason"].startswith(
        "13 of your posts here are too new to count: they went out less than 2 days ago"
    )
    assert "None of your older posts here" in fresh["instagram"]["reason"]

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        brand = (await t.made("viewer", "GET", "", None))["timezone"]
        tz = ZoneInfo(brand)
        fetched = list(
            (
                await session.execute(
                    select(Publication, IntegrationAccount.data_source_id)
                    .join(
                        IntegrationAccount,
                        IntegrationAccount.id == Publication.integration_account_id,
                    )
                    .where(Publication.id.in_(made))
                )
            ).all()
        )
        rows = [(p, s or UUID(int=0)) for p, s in fetched]
        numbers = await latest_numbers(
            session,
            UUID(t.brand),
            [(s, p.external_id or "") for p, s in rows],
            today=datetime.now(UTC).date(),
        )
        rated = sorted(
            rows,
            key=lambda r: Decimal(
                numbers[(r[1], r[0].external_id or "")].values["er_impressions"].value or "0"
            ),
            reverse=True,
        )
        # The four best went out at 18:00 brand time, four at 09:00, four at 13:00, each
        # ten days ago; the weakest went out an hour ago and is too young to count.
        day = (datetime.now(tz) - timedelta(days=10)).replace(minute=20, second=0, microsecond=0)
        for i, (p, _) in enumerate(rated[:12]):
            p.published_at = day.replace(hour=(18, 9, 13)[i // 4]).astimezone(UTC)
        rated[12][0].published_at = datetime.now(UTC) - timedelta(hours=1)
        expected_best = sorted(
            Decimal(numbers[(s, p.external_id or "")].values["er_impressions"].value or "0")
            for p, s in rated[:4]
        )

    found = await best_times(t)
    ig = found["instagram"]
    assert (ig["status"], ig["hour"], ig["time"], ig["timezone"]) == (
        "suggested",
        18,
        "18:00",
        brand,
    )
    assert (ig["posts"], ig["hour_posts"], ig["reason"]) == (12, 4, None)
    assert ig["method"] == "best_time@1"
    assert ig["data_realm"] == "demo"
    assert ig["hour_rate"]["classification"] == "calculated"
    assert ig["hour_rate"]["data_realm"] == "demo"
    assert Decimal(ig["hour_rate"]["value"]) == (
        (expected_best[1] + expected_best[2]) / 2
    ).quantize(Decimal("0.01"))
    assert (ig["hour_rate"]["rows"], ig["other_rate"]["rows"]) == (4, 8)
    assert Decimal(ig["hour_rate"]["value"]) > Decimal(ig["other_rate"]["value"])
    assert "not a tested cause" in ig["caveat"]
    assert [(h["hour"], h["posts"]) for h in ig["hours"]] == [(9, 4), (13, 4), (18, 4)]
    # Other channels have no posts: no suggestion borrowed from Instagram.
    assert found["facebook"]["status"] == "not_enough"

    # Another organization sees none of it, and cannot read this brand's suggestion.
    stranger = new_sub()
    other = await new_org(client, stranger)
    r = await client.get(
        f"/api/v1/orgs/{other['id']}/brands/{t.brand}/publishing/best-times",
        headers=auth(stranger),
    )
    assert r.status_code == 404, r.text
    r = await client.get(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}/publishing/best-times", headers=auth(stranger)
    )
    assert r.status_code in (403, 404), r.text
