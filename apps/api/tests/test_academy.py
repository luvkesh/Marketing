"""The Academy (``mos.academy``): the courses and each lesson's place in them, the lesson as
a class in the reader's language, the guide videos' links and what each person has finished."""

import contextlib
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml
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
# The first two lessons of the AI marketing director course; only the second has a video.
FIRST, SECOND, THIRD = "director-mindset", "meet-your-ai-team", "ask-for-an-answer"
REPO = Path(__file__).resolve().parents[3]
# Lessons the owner added to the plan's 48.
ADDED = ["06.11"]
LESSONS = 48 + len(ADDED)

MANIFEST: dict[str, Any] = {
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
            # Copies for phones held upright: the Hindi one was never uploaded.
            "tall": ["en", "hi"],
            "path": f"academy-{LESSON}/abc123",
            "fingerprint": "abc123",
            "built_at": "2026-12-20T20:00:00Z",
        },
        {
            "id": f"academy-{SECOND}",
            "kind": "academy",
            "title": {"en": "Meet your AI team", "hi": "अपनी AI टीम से मिलिए"},
            "summary": {"en": "The team", "hi": "टीम"},
            "languages": ["en", "hi"],
            "seconds": {"en": 300.0, "hi": 320.0},
            "chapters": [],
            "path": f"academy-{SECOND}/fed987",
        },
        {
            "id": f"academy-{THIRD}",
            "kind": "academy",
            "title": {"en": "Ask for an answer"},
            "summary": {"en": "Ask"},
            "languages": ["en"],
            "seconds": {"en": 100.0},
            "chapters": [],
            "path": f"academy-{THIRD}/aaa111",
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
    # The files themselves. Lesson 3's film is in the manifest but was never uploaded (a
    # partial upload), and lesson 2 has no poster: neither may be linked as if it were there.
    for v in MANIFEST["videos"]:
        if v["id"] == f"academy-{THIRD}":
            continue
        names = [f"{lang}.mp4" for lang in v["languages"]]
        names += [f"{lang}.tall.mp4" for lang in v.get("tall", []) if lang == "en"]
        if v["id"] != f"academy-{SECOND}":
            names.append("poster.jpg")
        for name in names:
            client.put_object(Bucket=BUCKET, Key=f"{v['path']}/{name}", Body=b"x")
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


def test_every_lesson_has_its_video_script_with_the_same_title_and_a_real_page() -> None:
    # Drawn from a script by the pipeline, or a film approved by hand (tools/video/finished).
    video = REPO / "tools" / "video"
    ids = course.lesson_ids()
    assert len(ids) == sum(len(m.lessons) for m in course.modules()), "lesson ids repeat"
    about = {
        i: [
            f
            for f in (
                video / "scripts" / f"academy-{i}.yaml",
                video / "finished" / f"academy-{i}" / "about.yaml",
            )
            if f.exists()
        ]
        for i in ids
    }
    assert {i: found for i, found in about.items() if len(found) != 1} == {}
    # The tile and the film's title card say the same words; "try" opens a page of the menu.
    nav = (REPO / "apps" / "web" / "lib" / "nav.ts").read_text(encoding="utf-8")
    pages = set(re.findall(r'segment:\s*"([^"]+)"', nav))
    for m in course.modules():
        for lesson in m.lessons:
            film = yaml.safe_load(about[lesson.id][0].read_text("utf-8"))
            assert film["title"]["en"] == lesson.title, lesson.id
            assert lesson.try_segment in pages, (lesson.id, lesson.try_segment)


def test_the_ai_director_course_leads_with_24_chapters_of_the_plans_lessons() -> None:
    lead, channels = course.courses()
    assert (lead.id, channels.id) == ("ai-director", "channels")
    assert len(lead.modules) == 24
    # The path is the plan's order, two lessons a chapter: 01.01, 01.02, 02.01 ... 24.02. The
    # owner's own lessons are numbered above the plan's ten, at the end of their chapter.
    refs = [p.lesson.workbook.ref for p in lead.places if p.lesson.workbook]
    assert refs == sorted([f"{n:02d}.{k:02d}" for n in range(1, 25) for k in (1, 2)] + ADDED)
    assert [p.position for p in lead.places] == list(range(1, LESSONS + 1))
    assert [p.chapter for p in lead.places] == [int(ref[:2]) for ref in refs]
    # The airline's story ends on "Next: one headline, one job".
    airline = course.find("airline-sentence")
    assert airline is not None
    assert lead.places[airline[1].position].lesson.id == "headline-with-a-goal"
    for p in lead.places:
        book = p.lesson.workbook
        assert book is not None
        assert book.languages == {"en", "hi"}, p.lesson.id
        assert book.said("hi").language == "hi"
        assert len(book.review) >= 2, p.lesson.id
    # The 28 channel lessons stay, as a second course, without workbooks.
    assert len(channels.places) == 28
    assert all(p.lesson.workbook is None for p in channels.places)
    assert course.find("goals-and-funnel") == (channels, channels.places[0])
    assert course.find("nothing-here") is None


def test_the_plan_marks_the_lessons_that_are_in_the_course() -> None:
    plan = yaml.safe_load((REPO / "docs/academy/curriculum-v3.yaml").read_text("utf-8"))
    in_course = {x["ref"]: x["lesson"] for x in plan["lessons"] if x["status"] == "in_course"}
    lead = course.courses()[0]
    assert in_course == {
        p.lesson.workbook.ref: p.lesson.id for p in lead.places if p.lesson.workbook
    }
    assert all("lesson" not in x for x in plan["lessons"] if x["status"] != "in_course")


def test_where_to_continue_skips_what_is_finished_and_what_cannot_be_opened() -> None:
    lead, channels = course.courses()
    first, second, third = lead.places[:3]
    # A lesson with a workbook can be opened before its video exists.
    assert course.next_unfinished(lead, set(), frozenset()) == first
    assert course.next_unfinished(lead, {first.lesson.id, third.lesson.id}, frozenset()) == second
    assert course.next_unfinished(lead, lead.lesson_ids, frozenset()) is None
    assert course.neighbours(lead, first, frozenset()) == (None, second)
    assert course.neighbours(lead, lead.places[-1], frozenset()) == (lead.places[-2], None)
    # A lesson with neither a video nor a workbook is not offered.
    a, b, c = channels.places[:3]
    assert course.next_unfinished(channels, set(), frozenset()) is None
    assert course.next_unfinished(channels, {a.lesson.id}, frozenset({c.lesson.id})) == c
    assert course.neighbours(channels, b, frozenset({a.lesson.id})) == (a, None)


def _write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lessons: str,
    change: tuple[str, str] | None = None,
) -> None:
    """A small course file with these lessons (and one piece of it changed) as the outline."""
    from mos.academy import course as c

    module = f"{{ id: m, course: one, title: M, summary: S, icon: x, lessons: [{lessons}] }}"
    text = (
        "tags:\n  a: { label: A }\n  b: { label: B }\n  d: { label: D }\n"
        "courses:\n  - { id: one, title: One, summary: S }\n"
        f"modules:\n  - {module}\n"
    )
    if change:
        assert change[0] in text
        text = text.replace(*change)
    f = tmp_path / "course.yaml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(c, "COURSE_FILE", f)
    c.outline.cache_clear()


def test_the_course_refuses_unknown_tags_levels_and_shared_tag_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mos.academy import course as c

    good = "{ id: l, title: T, summary: S, try: home, level: beginner, tags: [a, b, d] }"
    try:
        _write(tmp_path, monkeypatch, good)
        assert c.outline().courses[0].modules[0].lessons[0].tags == ("a", "b", "d")
        for bad in (
            good.replace("beginner", "guru"),
            good.replace("[a, b, d]", "[a, b]"),
            good.replace("[a, b, d]", "[a, b, z]"),
        ):
            _write(tmp_path, monkeypatch, bad)
            with pytest.raises(ValueError, match=r"level|tags"):
                c.outline()
        _write(tmp_path, monkeypatch, good, ("b: { label: B }", "b: { label: B, aliases: [a] }"))
        with pytest.raises(ValueError, match="share the name"):
            c.outline()
        # A lesson id used twice, a module of no course, a course with no module.
        _write(tmp_path, monkeypatch, f"{good}, {good}")
        with pytest.raises(ValueError, match="lesson id is used twice"):
            c.outline()
        _write(tmp_path, monkeypatch, good, ("course: one", "course: two"))
        with pytest.raises(ValueError, match="no course 'two'"):
            c.outline()
        _write(tmp_path, monkeypatch, good, ("One, summary: S }", "One, summary: S, extra: 1 }"))
        with pytest.raises(ValueError, match="course one: keys"):
            c.outline()
    finally:
        c.outline.cache_clear()


def test_a_workbook_is_whole_and_in_the_same_languages_throughout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mos.academy import course as c

    base = "id: l, title: T, summary: S, try: home, level: beginner, tags: [a, b, d]"
    book = (
        'ref: "01.01", challenge: { en: C, hi: च }, brief: { en: B, hi: ब }, '
        "review: [{ en: R1, hi: र1 }, { en: R2, hi: र2 }], practice: { en: P, hi: प }"
    )
    try:
        _write(tmp_path, monkeypatch, f"{{ {base}, {book} }}")
        lesson = c.outline().courses[0].modules[0].lessons[0]
        assert lesson.workbook is not None
        hindi = lesson.workbook.said("hi-IN")
        assert (hindi.language, hindi.challenge, hindi.review) == ("hi", "च", ("र1", "र2"))
        # Not written in Tamil: English throughout, never a mix.
        for asked in ("ta", None, "", "EN-in"):
            english = lesson.workbook.said(asked)
            assert (english.language, english.brief, english.practice) == ("en", "B", "P")
        for bad, why in (
            (book.replace(", practice: { en: P, hi: प }", ""), "keys"),  # a part is missing
            (book + ", quiz: { en: Q }", "keys"),  # an unknown part
            (book.replace('"01.01"', '"1.1"'), "ref"),
            (book.replace("{ en: C, hi: च }", "{ hi: च }"), "English"),
            (book.replace("{ en: B, hi: ब }", "{ en: B }"), "same languages"),
            (book.replace("{ en: R2, hi: र2 }", "{ en: R2 }"), "same languages"),
            (book.replace("{ en: P, hi: प }", '{ en: P, hi: " " }'), "empty"),
            (book.replace("[{ en: R1, hi: र1 }, { en: R2, hi: र2 }]", "[]"), "review"),
            (book.replace("hi:", "Hindi:"), "language code"),
        ):
            _write(tmp_path, monkeypatch, f"{{ {base}, {bad} }}")
            with pytest.raises(ValueError, match=why):
                c.outline()
        two = f"{{ {base}, {book} }}, {{ {base.replace('id: l', 'id: l2')}, {book} }}"
        _write(tmp_path, monkeypatch, two)
        with pytest.raises(ValueError, match="ref is used twice"):
            c.outline()
    finally:
        c.outline.cache_clear()


async def test_the_academy_lists_courses_chapters_and_lessons_with_their_videos(t: Team) -> None:
    r = await t.call("viewer", "GET", "/academy")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["videos_unavailable"] is None
    assert [c["id"] for c in body["courses"]] == ["ai-director", "channels"]
    lead, channels = body["courses"]
    assert [ch["id"] for ch in lead["chapters"]] == [m.id for m in course.courses()[0].modules]
    assert [ch["number"] for ch in lead["chapters"]] == list(range(1, 25))
    # Every lesson knows its place: "lesson 7 of 49" is chapter 4's first.
    assert [x["position"] for ch in lead["chapters"] for x in ch["lessons"]] == list(
        range(1, LESSONS + 1)
    )
    assert lead["chapters"][3]["lessons"][0]["position"] == 7
    assert (lead["finished"], lead["total"]) == (0, LESSONS)
    assert (channels["finished"], channels["total"]) == (0, 28)
    assert all(x["has_workbook"] for ch in lead["chapters"] for x in ch["lessons"])
    assert not any(x["has_workbook"] for ch in channels["chapters"] for x in ch["lessons"])
    # Where to start: lesson 1 can be opened before its video is made; in the channel course
    # only the one lesson with a video can.
    assert lead["next_lesson"] == {
        "id": FIRST,
        "title": course.courses()[0].places[0].lesson.title,
        "position": 1,
        "chapter": 1,
        "chapter_title": course.courses()[0].modules[0].title,
        "has_video": False,
    }
    assert channels["next_lesson"]["id"] == LESSON
    assert channels["next_lesson"]["has_video"] is True

    lessons = {x["id"]: x for c in body["courses"] for ch in c["chapters"] for x in ch["lessons"]}
    assert lessons[LESSON]["video"]["seconds"] == {"en": 140.5, "hi": 190.0}
    assert "X-Amz-Signature" in lessons[LESSON]["video"]["poster_url"]
    assert lessons["brand-voice"]["video"] is None  # not built yet
    assert lessons[FIRST]["video"] is None
    assert lessons[SECOND]["video"]["title"]["hi"] == "अपनी AI टीम से मिलिए"
    # Its poster was never uploaded: no link that would only show a broken image.
    assert lessons[SECOND]["video"]["poster_url"] is None
    # Lesson 3 is in the manifest but its film is not in the bucket: it is not "filmed".
    assert lessons[THIRD]["video"] is None
    # The list stays light: the workbook's texts come with the lesson itself.
    assert "challenge" not in lessons[FIRST]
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


async def test_a_lesson_is_a_class_in_the_readers_language_with_its_place_and_neighbours(
    t: Team,
) -> None:
    lead = course.courses()[0]
    book = lead.places[1].lesson.workbook
    assert book is not None

    r = await t.call("viewer", "GET", f"/academy/lessons/{SECOND}?lang=hi")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["lesson"]["id"] == SECOND
    assert body["lesson"]["position"] == 2
    assert body["course"] == {
        "id": "ai-director",
        "title": lead.title,
        "finished": 0,
        "total": LESSONS,
        "chapters": 24,
    }
    assert body["chapter"] == {
        "id": lead.modules[0].id,
        "number": 1,
        "title": lead.modules[0].title,
        "icon": "compass",
    }
    assert body["workbook"] == {
        "language": "hi",
        "challenge": book.challenge["hi"],
        "brief": book.brief["hi"],
        "review": [check["hi"] for check in book.review],
        "practice": book.practice["hi"],
    }
    # Its video is made: a short-lived link per language, as for any video.
    tracks = {x["language"]: x for x in body["video"]["tracks"]}
    assert set(tracks) == {"en", "hi"}
    assert f"academy-{SECOND}/fed987/hi.mp4" in tracks["hi"]["video_url"]
    assert (body["previous"]["id"], body["previous"]["has_video"]) == (FIRST, False)
    assert (body["next"]["id"], body["next"]["position"], body["next"]["chapter"]) == (THIRD, 3, 2)

    # A region is the language; a language the lesson is not written in reads in English.
    for asked, language in (("hi-IN", "hi"), ("en", "en"), ("ta", "en"), ("xx-nonsense", "en")):
        said = (await t.call("viewer", "GET", f"/academy/lessons/{SECOND}?lang={asked}")).json()
        assert said["workbook"]["language"] == language, asked
        assert said["workbook"]["brief"] == book.brief[language]
    plain = (await t.call("viewer", "GET", f"/academy/lessons/{SECOND}")).json()
    assert plain["workbook"]["challenge"] == book.challenge["en"]

    # Lesson 1 has no video yet: the class is there, the player is not.
    first = (await t.call("viewer", "GET", f"/academy/lessons/{FIRST}")).json()
    assert first["video"] is None
    assert first["lesson"]["video"] is None
    assert first["workbook"]["review"] == [c["en"] for c in lead.places[0].lesson.workbook.review]  # type: ignore[union-attr]
    assert first["previous"] is None
    assert first["next"]["id"] == SECOND
    assert first["next"]["has_video"] is True

    # A channel lesson: a video, no workbook, and only neighbours that can be opened.
    old = (await t.call("viewer", "GET", f"/academy/lessons/{LESSON}")).json()
    assert old["workbook"] is None
    assert old["video"]["chapters"][0]["title"]["hi"] == "एक"
    assert (old["course"]["id"], old["course"]["total"], old["lesson"]["position"]) == (
        "channels",
        28,
        1,
    )
    assert old["previous"] is None
    assert old["next"] is None

    for bad in ("no-such-lesson", f"academy-{SECOND}", "video:onboarding-first-day"):
        r = await t.call("viewer", "GET", f"/academy/lessons/{bad}")
        assert r.status_code == 404, bad
    long = await t.call("viewer", "GET", f"/academy/lessons/{SECOND}?lang={'h' * 40}")
    assert long.status_code == 422


async def test_a_video_gives_short_lived_links_per_language(t: Team) -> None:
    r = await t.call("viewer", "GET", f"/academy/videos/academy-{LESSON}")
    assert r.status_code == 200, r.text
    tracks = {x["language"]: x for x in r.json()["tracks"]}
    assert set(tracks) == {"en", "hi"}
    assert tracks["hi"]["name"] == "हिन्दी"
    assert f"academy-{LESSON}/abc123/hi.mp4" in tracks["hi"]["video_url"]
    assert "hi.chapters.vtt" in tracks["hi"]["chapters_url"]
    # The browser may keep the film, and the same link is handed out again for a while, so a
    # second visit comes from its cache instead of downloading the film again.
    assert "response-cache-control=private" in tracks["hi"]["video_url"]
    again = await t.call("viewer", "GET", f"/academy/videos/academy-{LESSON}")
    assert {x["language"]: x for x in again.json()["tracks"]}["hi"]["video_url"] == (
        tracks["hi"]["video_url"]
    )
    assert r.json()["chapters"][0]["title"]["hi"] == "एक"
    # The copy for a phone held upright, only in the language whose copy is really there; its
    # poster was never uploaded, so the player falls back to the wide one.
    assert f"academy-{LESSON}/abc123/en.tall.mp4" in tracks["en"]["tall"]["video_url"]
    assert "X-Amz-Signature" in tracks["en"]["tall"]["video_url"]
    assert tracks["en"]["tall"]["poster_url"] is None
    assert tracks["hi"]["tall"] is None
    missing = await t.call("viewer", "GET", "/academy/videos/academy-brand-voice")
    assert missing.status_code == 404
    # In the manifest, but its film was never uploaded: not offered as playable.
    unuploaded = await t.call("viewer", "GET", f"/academy/videos/academy-{THIRD}")
    assert unuploaded.status_code == 404


async def test_a_lesson_with_nothing_to_open_has_no_page_and_cannot_be_finished(t: Team) -> None:
    # brand-voice (channel course) has no workbook and no video yet: "coming soon".
    page = await t.call("viewer", "GET", "/academy/lessons/brand-voice")
    assert page.status_code == 404
    mark = await t.call("viewer", "PUT", "/academy/finished/brand-voice")
    assert mark.status_code == 404
    # A mark made before can still be taken away.
    assert (await t.call("viewer", "DELETE", "/academy/finished/brand-voice")).status_code == 204
    body = (await t.call("viewer", "GET", "/academy")).json()
    assert body["courses"][1]["finished"] == 0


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
    lessons = {x["id"]: x for c in mine["courses"] for ch in c["chapters"] for x in ch["lessons"]}
    assert lessons[LESSON]["finished_at"] == first
    theirs = (await t.call("marketer", "GET", "/academy")).json()
    assert theirs["finished"] == 0  # another person's progress is their own

    # Progress is counted per course, and each course says where to continue.
    lead, channels = mine["courses"]
    assert (lead["finished"], channels["finished"]) == (0, 1)
    assert channels["next_lesson"] is None  # nothing else there can be opened yet
    for lesson in (FIRST, THIRD):
        assert (await t.call("viewer", "PUT", f"/academy/finished/{lesson}")).status_code == 200
    lead = (await t.call("viewer", "GET", "/academy")).json()["courses"][0]
    assert (lead["finished"], lead["total"]) == (2, LESSONS)
    assert (lead["next_lesson"]["id"], lead["next_lesson"]["position"]) == (SECOND, 2)
    page = (await t.call("viewer", "GET", f"/academy/lessons/{FIRST}")).json()
    assert page["lesson"]["finished_at"] is not None
    assert page["course"]["finished"] == 2
    their_lead = (await t.call("marketer", "GET", "/academy")).json()["courses"][0]
    assert (their_lead["finished"], their_lead["next_lesson"]["id"]) == (0, FIRST)
    their_page = (await t.call("marketer", "GET", f"/academy/lessons/{FIRST}")).json()
    assert their_page["lesson"]["finished_at"] is None
    for lesson in (FIRST, THIRD):
        assert (await t.call("viewer", "DELETE", f"/academy/finished/{lesson}")).status_code == 204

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
    assert actions == [
        "academy.finished",
        "academy.finished",
        "academy.finished",
        "academy.finished",
        "academy.unfinished",
        "academy.unfinished",
        "academy.unfinished",
    ]


async def test_another_business_cannot_read_or_mark(client: AsyncClient, t: Team) -> None:
    outsider = new_sub()
    for method, path in (
        ("GET", "/academy"),
        ("GET", f"/academy/videos/academy-{LESSON}"),
        ("GET", f"/academy/lessons/{SECOND}"),
        ("GET", f"/academy/lessons/{SECOND}?lang=hi"),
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
        lessons = [x for c in body["courses"] for ch in c["chapters"] for x in ch["lessons"]]
        assert all(x["video"] is None for x in lessons)
        assert body["guides"] == []
        r = await t.call("owner", "GET", f"/academy/videos/academy-{LESSON}")
        assert r.status_code == 404
        # The classes can still be worked through; the channel lessons wait for their videos.
        lead, channels = body["courses"]
        assert (lead["next_lesson"]["id"], lead["next_lesson"]["has_video"]) == (FIRST, False)
        assert channels["next_lesson"] is None
        page = (await t.call("owner", "GET", f"/academy/lessons/{FIRST}?lang=hi")).json()
        assert page["video"] is None
        assert page["workbook"]["language"] == "hi"
        assert page["next"]["id"] == SECOND
        _: Any = c
