"""Video ads from the brand's posts: candidates and the plan in code (backlog H.8.1, H.8.2)."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.video import planner
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import approved_adaptation
from tests.test_publish_engine import attempt, scheduled

COPY = {
    "text": "Fly with Skyways from 2,999 this Diwali. Book by Sunday! "
    "https://skyways.example/diwali #diwali @skyways"
}


def images(n: int, width: int = 1080, height: int = 1080) -> list[planner.Image]:
    return [planner.Image(uuid4(), width, height) for _ in range(n)]


def test_captions_drop_links_tags_and_mentions_and_fit_one_line() -> None:
    assert planner.captions(COPY) == ["Fly with Skyways from 2,999 this Diwali.", "Book by Sunday!"]
    long = {"text": " ".join(["word"] * 40)}
    assert all(len(c) <= planner.CAPTION_CHARS for c in planner.captions(long))


def test_a_plan_is_9_16_keeps_the_bottom_clear_and_times_add_up() -> None:
    logo = uuid4()
    plan = planner.plan(COPY, images(3), logo, 15)
    assert plan["canvas"] == {"width": 1080, "height": 1920, "ratio": "9:16", "fps": 30}
    assert plan["caption_box"]["bottom"] <= 1 - planner.SAFE_BOTTOM
    scenes = plan["scenes"]
    assert len(scenes) == 3
    assert sum(s["duration_ms"] for s in scenes) == 15_000
    assert [s["start_ms"] for s in scenes] == [0, 5_000, 10_000]
    assert [s["caption"] for s in scenes] == [*planner.captions(COPY), None]
    assert scenes[0]["crop"] == {"x": 236, "y": 0, "width": 607, "height": 1080}
    assert plan["logo"]["asset_version_id"] == str(logo)
    assert plan["audio"] is None
    tall = planner.plan(COPY, images(1, 1080, 2400), None, 6)
    assert tall["scenes"][0]["crop"] == {"x": 0, "y": 240, "width": 1080, "height": 1920}
    assert any("No logo" in n for n in tall["notes"])


@pytest.mark.parametrize(
    ("seconds", "count", "code"),
    [(91, 1, "too_long"), (31, 1, "ad_length"), (5, 1, "ad_length"), (10, 0, "no_images")],
)
def test_a_plan_over_90_seconds_or_outside_ad_length_is_refused(
    seconds: int, count: int, code: str
) -> None:
    with pytest.raises(planner.PlanError) as e:
        planner.plan(COPY, images(count), None, seconds)
    assert e.value.code == code


def test_each_scene_lasts_at_least_two_seconds() -> None:
    many = {"text": ". ".join(f"Line {i}" for i in range(20)) + "."}
    plan = planner.plan(many, images(1), None, 6)
    assert len(plan["scenes"]) == 3
    assert min(s["duration_ms"] for s in plan["scenes"]) >= planner.MIN_SCENE_MS
    assert any("left out" in n for n in plan["notes"])


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def posted(t: Team, test_db: DbHandles, store: S3ObjectStore) -> dict[str, Any]:
    adaptation = await approved_adaptation(t, test_db, copy=COPY)
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}", adaptation)
    assert (await attempt(t, test_db, store, pub)).status == "published"
    return pub


@pytest.mark.integration
async def test_only_posts_with_usable_images_are_offered_and_planned(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    pub = await posted(t, test_db, s3_store)
    other = await posted(t, test_db, s3_store)
    waiting = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}")

    system = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(system, test_db.app_maker) as s:
        await s.execute(
            text(
                "UPDATE creative_asset SET status = 'archived' WHERE id IN (SELECT asset_id"
                " FROM asset_version WHERE id = ANY(SELECT unnest(asset_version_ids)"
                " FROM channel_adaptation WHERE id = :a))"
            ),
            {"a": other["adaptation_id"]},
        )

    path = "/video-ads/candidates?realm=demo"
    found = (await t.call("marketer", "GET", path)).json()
    assert [c["publication_id"] for c in found] == [pub["id"]]
    rate = found[0]["engagement_rate"]
    assert (rate["kpi"], rate["status"]) == ("er_impressions", "unavailable")

    body = {"publication_id": pub["id"], "seconds": 12}
    assert problem(await t.call("viewer", "POST", "/video-plans", body)) == (403, "forbidden")
    too_long = {**body, "seconds": 95}
    assert problem(await t.call("marketer", "POST", "/video-plans", too_long)) == (
        422,
        "too_long",
    )
    archived = {"publication_id": other["id"]}
    assert problem(await t.call("marketer", "POST", "/video-plans", archived)) == (
        409,
        "media_not_usable",
    )
    unpublished = {"publication_id": waiting["id"]}
    assert problem(await t.call("marketer", "POST", "/video-plans", unpublished)) == (
        409,
        "not_published",
    )

    made = await t.made("marketer", "POST", "/video-plans", body)
    assert (made["seconds"], made["status"], made["method"]) == (12, "planned", "video_plan@1")
    assert made["data_realm"] == pub["data_realm"]
    assert [s["caption"] for s in made["plan"]["scenes"]] == planner.captions(COPY)
    listed = (await t.call("viewer", "GET", "/video-plans")).json()
    assert [p["id"] for p in listed] == [made["id"]]
    assert (await t.call("viewer", "GET", f"/video-plans/{made['id']}")).json()["id"] == made["id"]
