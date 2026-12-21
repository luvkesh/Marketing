"""The Academy (``mos.academy``): the course, the guide videos' links and what each person
has finished."""

import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.academy import course
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_sub
from tests.test_ad_launch import system
from tests.test_calendar import Team, team

BUCKET = "mos-guide-videos-test"
LESSON = "goals-and-funnel"

MANIFEST = {
    "videos": [
        {
            "id": f"academy-{LESSON}",
            "kind": "academy",
            "title": {"en": "Set goals that lead to sales", "hi": "बिक्री तक ले जाने वाले लक्ष्य"},
            "summary": {"en": "Goals", "hi": "लक्ष्य"},
            "icon": "compass",
            "languages": ["en", "hi"],
            "seconds": {"en": 140.5, "hi": 190.0},
            "chapters": [
                {"id": "one", "title": {"en": "One", "hi": "एक"}, "start": {"en": 0, "hi": 0}}
            ],
            "path": f"academy-{LESSON}/abc123",
            "fingerprint": "abc123",
            "built_at": "2026-12-20T20:00:00Z",
        },
        {
            "id": "onboarding-first-day",
            "kind": "explainer",
            "title": {"en": "Your first day"},
            "summary": {"en": "Set up"},
            "languages": ["en"],
            "seconds": {"en": 200},
            "chapters": [],
            "path": "onboarding-first-day/def456",
        },
    ]
}


def settings_for(store: S3ObjectStore, bucket: str | None) -> Settings:
    endpoint = store._client.meta.endpoint_url
    return Settings(
        environment="ci",
        guide_videos_bucket=bucket,
        s3_endpoint_url=endpoint,
        s3_access_key_id="test",
        s3_secret_access_key=SecretStr("test"),
    )


@pytest.fixture(scope="module")
def published(s3_store: S3ObjectStore) -> str:
    client = s3_store._client
    with contextlib.suppress(client.exceptions.BucketAlreadyOwnedByYou):
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"}
        )
    client.put_object(Bucket=BUCKET, Key="manifest.json", Body=json.dumps(MANIFEST).encode())
    return BUCKET


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, published: str
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=settings_for(s3_store, published)):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_the_course_has_a_video_script_for_every_lesson() -> None:
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[3] / "tools" / "video" / "scripts"
    ids = course.lesson_ids()
    assert len(ids) == sum(len(m.lessons) for m in course.modules()), "lesson ids repeat"
    missing = sorted(i for i in ids if not (scripts / f"academy-{i}.yaml").exists())
    assert not missing, missing


def test_the_course_refuses_unknown_tags_levels_and_shared_tag_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mos.academy import course as c

    def outline(
        lesson: str, tags: str = "a: { label: A }\n  b: { label: B }\n  d: { label: D }"
    ) -> None:
        f = tmp_path / "course.yaml"
        module = f"{{ id: m, title: M, summary: S, icon: x, lessons: [{lesson}] }}"
        f.write_text(f"tags:\n  {tags}\nmodules:\n  - {module}\n")
        monkeypatch.setattr(c, "COURSE_FILE", f)
        c.course.cache_clear()

    good = "{ id: l, title: T, summary: S, try: home, level: beginner, tags: [a, b, d] }"
    try:
        outline(good)
        assert c.course().modules[0].lessons[0].tags == ("a", "b", "d")
        for bad in (
            good.replace("beginner", "guru"),
            good.replace("[a, b, d]", "[a, b]"),
            good.replace("[a, b, d]", "[a, b, z]"),
        ):
            outline(bad)
            with pytest.raises(ValueError, match=r"level|tags"):
                c.course()
        outline(good, "a: { label: A, aliases: [roas] }\n  b: { label: ROAS }\n  d: { label: D }")
        with pytest.raises(ValueError, match="share the name"):
            c.course()
    finally:
        c.course.cache_clear()


async def test_the_academy_lists_lessons_with_their_videos_and_the_explainers(t: Team) -> None:
    r = await t.call("viewer", "GET", "/academy")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["videos_unavailable"] is None
    assert [m["id"] for m in body["modules"]] == [m.id for m in course.modules()]
    lessons = {x["id"]: x for m in body["modules"] for x in m["lessons"]}
    assert lessons[LESSON]["video"]["seconds"] == {"en": 140.5, "hi": 190.0}
    assert "X-Amz-Signature" in lessons[LESSON]["video"]["poster_url"]
    assert lessons["brand-voice"]["video"] is None  # not built yet
    # Search facets: every lesson has a level and three or more known tags.
    assert body["levels"] == ["beginner", "intermediate", "expert"]
    tag_ids = {tag["id"] for tag in body["tags"]}
    for x in lessons.values():
        assert x["level"] in body["levels"]
        assert len(x["tags"]) >= 3
        assert set(x["tags"]) <= tag_ids
    roas = next(tag for tag in body["tags"] if tag["id"] == "roas")
    assert "return on ad spend" in roas["aliases"]
    assert [g["item"] for g in body["guides"]] == ["video:onboarding-first-day"]
    assert body["finished"] == 0
    assert body["total"] == len(course.lesson_ids()) + 1


async def test_a_video_gives_short_lived_links_per_language(t: Team) -> None:
    r = await t.call("viewer", "GET", f"/academy/videos/academy-{LESSON}")
    assert r.status_code == 200, r.text
    tracks = {x["language"]: x for x in r.json()["tracks"]}
    assert set(tracks) == {"en", "hi"}
    assert tracks["hi"]["name"] == "हिन्दी"
    assert f"academy-{LESSON}/abc123/hi.mp4" in tracks["hi"]["video_url"]
    assert "hi.chapters.vtt" in tracks["hi"]["chapters_url"]
    assert r.json()["chapters"][0]["title"]["hi"] == "एक"
    missing = await t.call("viewer", "GET", "/academy/videos/academy-brand-voice")
    assert missing.status_code == 404


async def test_each_person_marks_their_own_progress_and_it_is_audited(
    t: Team, test_db: DbHandles
) -> None:
    done = await t.call("viewer", "PUT", f"/academy/finished/{LESSON}")
    assert done.status_code == 200, done.text
    first = done.json()["finished_at"]
    again = await t.call("viewer", "PUT", f"/academy/finished/{LESSON}")
    assert again.json()["finished_at"] == first  # doing it again changes nothing
    guide = await t.call("viewer", "PUT", "/academy/finished/video:onboarding-first-day")
    assert guide.status_code == 200, guide.text

    mine = (await t.call("viewer", "GET", "/academy")).json()
    assert mine["finished"] == 2
    lessons = {x["id"]: x for m in mine["modules"] for x in m["lessons"]}
    assert lessons[LESSON]["finished_at"] == first
    theirs = (await t.call("marketer", "GET", "/academy")).json()
    assert theirs["finished"] == 0  # another person's progress is their own

    for bad in ("no-such-lesson", "video:academy-" + LESSON, "video:nothing-here"):
        r = await t.call("viewer", "PUT", f"/academy/finished/{bad}")
        assert r.status_code == 404, bad

    gone = await t.call("viewer", "DELETE", f"/academy/finished/{LESSON}")
    assert gone.status_code == 204
    assert (await t.call("viewer", "GET", "/academy")).json()["finished"] == 1

    async with tenant_session(system(t), test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.organization_id == UUID(t.org))
                .where(AuditEvent.action.like("academy.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == ["academy.finished", "academy.finished", "academy.unfinished"]


async def test_another_business_cannot_read_or_mark(client: AsyncClient, t: Team) -> None:
    outsider = new_sub()
    for method, path in (
        ("GET", "/academy"),
        ("GET", f"/academy/videos/academy-{LESSON}"),
        ("PUT", f"/academy/finished/{LESSON}"),
        ("DELETE", f"/academy/finished/{LESSON}"),
    ):
        r = await client.request(method, f"{t.base}{path}", headers=auth(outsider))
        assert r.status_code in (403, 404), (method, path, r.status_code)


async def test_without_a_bucket_the_academy_says_videos_are_not_set_up(
    test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    async for c in make_client(test_db, store=s3_store, settings=settings_for(s3_store, None)):
        t = await team(c, test_db)
        body = (await t.call("owner", "GET", "/academy")).json()
        assert body["videos_unavailable"] == "not_set_up"
        assert all(x["video"] is None for m in body["modules"] for x in m["lessons"])
        assert body["guides"] == []
        r = await t.call("owner", "GET", f"/academy/videos/academy-{LESSON}")
        assert r.status_code == 404
        _: Any = c
