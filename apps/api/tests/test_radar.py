"""Spark Radar: accounts watched on the twin, standout videos found by their lift in code
(missing views are unavailable, never 0), what was different about them, opening lines
saved, and seven videos handed to the AI director."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.creative import video_director
from mos.creative.video_maker_models import VideoProject
from mos.radar import service, spark
from mos.radar.models import RadarVideo
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_video_director import directors

NOW = datetime(2026, 12, 28, 12, tzinfo=UTC)


def seen(
    n: int, views: int | None, opening: str = "Our new menu", days: int = 3, **kw: Any
) -> spark.Seen:
    return spark.Seen(
        key=str(n),
        opening=opening,
        kind=kw.get("kind", "reel"),
        seconds=kw.get("seconds", 40),
        posted_at=NOW - timedelta(days=days),
        views=views,
        comments=kw.get("comments"),
    )


def test_lift_is_views_over_the_accounts_usual_or_unavailable() -> None:
    others = [seen(i, v) for i, v in enumerate((900, 1_000, 1_100, 1_000, 5_000))]
    # The median (1,000), not the mean, so one other big video does not hide a new one.
    assert spark.lift(seen(9, 4_000), others, NOW) == (Decimal("4.00"), 1_000, None)
    assert spark.lift(seen(9, None), others, NOW) == (None, None, spark.NO_VIEWS)
    assert spark.lift(seen(9, 4_000, days=0), others, NOW)[2] == spark.TOO_NEW
    # Videos without views, or too new, do not count as others.
    thin = [*others[:4], seen(5, None), seen(6, 1_000, days=0)]
    assert spark.lift(seen(9, 4_000), thin, NOW)[2] == spark.TOO_FEW
    zeros = [seen(i, 0) for i in range(5)]
    assert spark.lift(seen(9, 10), zeros, NOW) == (None, 0, spark.ZERO_BASE)


def test_why_names_only_what_was_rare_with_its_count() -> None:
    others = [seen(i, 1_000, seconds=40, comments=5) for i in range(6)]
    others.append(seen(7, 1_000, "Why is it raining?", seconds=40, comments=5))
    standout = seen(9, 9_000, "I stopped meal prepping on Sundays", seconds=20, comments=200)
    found = {w["trait"]: w["text"] for w in spark.why(standout, others)}
    assert found["personal"] == "It opens with a first-person story; 0 of its 7 other videos do."
    assert found["shorter"] == "It runs 20 s, shorter than its usual 40 s."
    assert "talk" in found
    # Most others open in eight words or fewer too, so that is not named.
    assert "short" not in found
    assert "question" not in found
    assert "format" not in found
    assert spark.why(standout, []) == []


def test_opening_lines_and_patterns() -> None:
    assert spark.opening_line("\n#travel\n3 mistakes I made in Goa #goa\nmore") == (
        "3 mistakes I made in Goa"
    )
    assert spark.opening_line("") == ""
    assert len(spark.opening_line("word " * 100)) == spark.MAX_OPENING
    assert spark.pattern("How I planned a week in Kerala for ₹20,000") == (
        "How I planned a week in Kerala for [number]"
    )
    assert spark.traits_of("Stop booking hotels like this") == {"push", "short"}
    assert "how" in spark.traits_of("How to pack in 10 minutes")


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_standouts_are_found_explained_saved_and_planned(
    t: Team, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A live brand has no reader until the connector reads with its Instagram token.
    live = {"platform": "instagram", "handle": "@goa_trips"}
    refused = await t.call("marketer", "POST", "/radar-accounts", live)
    assert problem(refused) == (422, "no_read_connector")
    assert refused.json()["title"] == service.LIVE_NEEDS
    demo = {**live, "realm": "demo"}
    assert (await t.call("viewer", "POST", "/radar-accounts", demo)).status_code == 403
    watched = await t.made("marketer", "POST", "/radar-accounts", demo)
    assert watched["handle"] == "goa_trips"
    assert watched["read_at"] is not None
    assert watched["read_problem"] is None
    assert problem(await t.call("marketer", "POST", "/radar-accounts", demo)) == (
        409,
        "account_watched",
    )
    hidden = await t.made("marketer", "POST", "/radar-accounts", {**demo, "handle": "kid_private"})
    assert hidden["read_problem"] == service.NOT_READABLE

    sparks: list[dict[str, Any]] = (await t.call("viewer", "GET", "/radar-sparks")).json()
    assert len(sparks) == 2
    lifts = [Decimal(s["lift"]["value"]) for s in sparks]
    assert lifts == sorted(lifts, reverse=True)
    assert lifts[-1] >= spark.STANDOUT_LIFT
    top = sparks[0]
    assert top["lift"]["classification"] == "calculated"
    assert top["lift"]["inputs"]["usual_views"] is not None
    assert top["why"], "a standout says what was different about it"
    assert top["permalink"] is None  # demo videos link nowhere
    assert top["thumbnail_url"] is None  # nor show a made-up picture
    assert top["standout"] is True
    # Every video of the account, newest first, each with its views and lift.
    every = (await t.call("viewer", "GET", f"/radar-accounts/{watched['id']}/videos")).json()
    assert len(every) == 18
    assert all(v["views"] is not None for v in every)
    assert [v["posted_at"] for v in every] == sorted((v["posted_at"] for v in every), reverse=True)
    assert sum(v["standout"] for v in every) == 2
    assert top["data_realm"] == "demo"

    # An account without view counts has no standouts: unavailable, never 0.
    await t.made("marketer", "POST", "/radar-accounts", {**demo, "handle": "chef_noviews"})
    assert len((await t.call("viewer", "GET", "/radar-sparks")).json()) == 2
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        reasons = set(
            await s.scalars(select(RadarVideo.lift_reason).where(RadarVideo.views.is_(None)))
        )
    assert reasons == {spark.NO_VIEWS}

    # Reading again adds the newer video and keeps the rest.
    again = (await t.call("marketer", "POST", f"/radar-accounts/{watched['id']}/read")).json()
    assert again["read_at"] >= watched["read_at"]

    saved = await t.made(
        "marketer",
        "POST",
        "/radar-hooks",
        {"text": top["opening_line"][:80], "video_id": top["id"]},
    )
    assert saved["came_from"] == "@goa_trips on Instagram"
    assert saved["pattern_rule"] == "spark-pattern@1"
    assert problem(
        await t.call("marketer", "POST", "/radar-hooks", {"text": top["opening_line"][:80]})
    ) == (409, "hook_saved")
    kept = (await t.call("viewer", "GET", "/radar-sparks?status=kept")).json()
    assert [s["id"] for s in kept] == [top["id"]]
    own = await t.made("marketer", "POST", "/radar-hooks", {"text": "Nobody tells you this"})
    assert own["came_from"] == "Written by you"

    # Seven videos for the AI director, the chosen lines taken in turn.
    agents = directors()
    monkeypatch.setattr(video_director, "registry", lambda: agents)
    week = {"hook_ids": [saved["id"], own["id"]], "topic": "Monsoon trips to Kerala"}
    assert (await t.call("viewer", "POST", "/radar-week", week)).status_code == 403
    planned = await t.call("marketer", "POST", "/radar-week", week)
    assert planned.status_code == 202, planned.text
    titles = [p["title"] for p in planned.json()]
    assert len(titles) == 7
    assert titles[1] == "Spark Radar 2 of 7: Nobody tells you this"
    assert {p["status"] for p in planned.json()} == {"drafting"}
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        projects = list(
            await s.scalars(select(VideoProject).where(VideoProject.title.like("Spark Radar %")))
        )
    assert {p.shots["_director"]["hook_words"] for p in projects} == {
        saved["text"],
        "Nobody tells you this",
    }
    uses = {h["id"]: h["uses"] for h in (await t.call("viewer", "GET", "/radar-hooks")).json()}
    assert uses == {saved["id"]: 4, own["id"]: 3}

    dismissed = await t.made(
        "marketer", "POST", f"/radar-sparks/{sparks[1]['id']}/decision", {"status": "dismissed"}
    )
    assert dismissed["status"] == "dismissed"
    assert [s["id"] for s in (await t.call("viewer", "GET", "/radar-sparks")).json()] == [top["id"]]
    paused = await t.made(
        "marketer", "POST", f"/radar-accounts/{watched['id']}/pause", {"paused": True}
    )
    assert paused["status"] == "paused"
    assert (await t.call("viewer", "GET", "/radar-sparks")).json() == []
    deleted = await t.call("marketer", "DELETE", f"/radar-hooks/{own['id']}")
    assert deleted.status_code == 204

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = set(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.action.like("radar.%"))
            )
        )
    assert {
        "radar.account_added",
        "radar.account_read",
        "radar.hook_saved",
        "radar.week_planned",
        "radar.video_decided",
        "radar.account_paused",
        "radar.hook_deleted",
    } <= actions


@pytest.mark.integration
async def test_creators_and_competitors_are_watched_once(t: Team) -> None:
    await t.made(
        "marketer",
        "POST",
        "/creators",
        {"platform": "youtube", "handle": "kerala_vlogs", "realm": "demo"},
    )
    added = (await t.call("marketer", "POST", "/radar-accounts/from-lists")).json()
    assert [(a["platform"], a["handle"], a["source"]) for a in added] == [
        ("youtube", "kerala_vlogs", "creator")
    ]
    assert (await t.call("marketer", "POST", "/radar-accounts/from-lists")).json() == []


@pytest.mark.integration
async def test_text_youtube_asks_to_refresh_is_forgotten_after_30_days(
    t: Team, test_db: DbHandles
) -> None:
    yt = await t.made(
        "marketer",
        "POST",
        "/radar-accounts",
        {"platform": "youtube", "handle": "trip_shorts", "realm": "demo"},
    )
    ig = await t.made(
        "marketer",
        "POST",
        "/radar-accounts",
        {"platform": "instagram", "handle": "trip_reels", "realm": "demo"},
    )
    ctx = OrgContext(UUID(t.org), "system", None)
    old = datetime.now(UTC) - timedelta(days=31)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await session.execute(update(RadarVideo).values(read_at=old))
        gone = await service.forget_old_text(session, UUID(t.brand), datetime.now(UTC))
        left = set(await session.scalars(select(RadarVideo.account_id)))
    assert gone > 0
    assert left == {UUID(ig["id"])}
    assert UUID(yt["id"]) not in left
