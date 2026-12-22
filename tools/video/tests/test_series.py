"""A lesson's place in its course, on its title card and its end card."""

from pathlib import Path

import pytest

from mosvideo.series import series

COURSE = """
courses:
  - { id: second, title: Second }
  - { id: first, title: First }
modules:
  - id: a
    course: first
    lessons:
      - { ref: "01.01", id: one, title: One }
      - { ref: "01.02", id: two, title: Two }
  - id: old
    course: second
    lessons:
      - { id: plain, title: Plain }
      - { ref: "03.10", id: last, title: Last }
  - id: b
    course: first
    lessons:
      - { ref: "02.01", id: three, title: Three }
"""


def _files(tmp_path: Path) -> tuple[Path, Path]:
    course = tmp_path / "course.yaml"
    course.write_text(COURSE, encoding="utf-8")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "academy-two.yaml").write_text("title: { en: The second, hi: दूसरा }\n", encoding="utf-8")
    (scripts / "academy-three.yaml").write_text("title: { en: The third }\n", encoding="utf-8")
    return course, scripts


def test_a_lesson_says_where_it_stands_and_what_follows(tmp_path: Path) -> None:
    course, scripts = _files(tmp_path)
    got = series("academy-one", ["en", "hi", "ta"], course, scripts)
    assert got == {
        "en": {"kicker": "Chapter 1 · Lesson 1", "next": {"label": "Next", "title": "The second"}},
        "hi": {"kicker": "अध्याय 1 · पाठ 1", "next": {"label": "अगला पाठ", "title": "दूसरा"}},
    }  # no words for Tamil yet: no lines, not English ones
    # The next chapter's first lesson follows; its film has no Hindi title yet.
    two = series("academy-two", ["en", "hi"], course, scripts)
    assert two["en"]["next"] == {"label": "Next", "title": "The third"}
    assert two["hi"] == {"kicker": "अध्याय 1 · पाठ 2", "next": None}


def test_the_last_lesson_of_a_course_points_nowhere(tmp_path: Path) -> None:
    course, scripts = _files(tmp_path)
    # `three` ends its course; the lesson after it in the file belongs to another one.
    assert series("academy-three", ["en"], course, scripts) == {
        "en": {"kicker": "Chapter 2 · Lesson 1", "next": None}
    }
    assert series("academy-last", ["en"], course, scripts)["en"]["kicker"] == "Chapter 3 · Lesson 10"


def test_a_video_outside_a_numbered_course_has_no_place(tmp_path: Path) -> None:
    course, scripts = _files(tmp_path)
    assert series("academy-plain", ["en"], course, scripts) == {}  # a lesson without a ref
    assert series("onboarding", ["en"], course, scripts) == {}
    assert series("academy-one", ["en"], tmp_path / "none.yaml", scripts) == {}


def test_the_48_lessons_of_the_course_know_their_place() -> None:
    first = series("academy-director-mindset", ["en", "hi"])
    assert first["en"]["kicker"] == "Chapter 1 · Lesson 1"
    assert first["hi"]["kicker"] == "अध्याय 1 · पाठ 1"
    assert first["en"]["next"] and first["en"]["next"]["label"] == "Next"
    assert series("academy-instagram", ["en"]) == {}  # the channel course has no numbers


def test_the_cards_of_a_lesson_carry_its_place(monkeypatch: pytest.MonkeyPatch) -> None:
    from mosvideo import build
    from mosvideo.script import load

    script = load(build.HERE / "scripts/academy-director-mindset.yaml")
    items = {i["key"]: i for i in build._overlay_spec(script, "hi")["items"]}
    assert items["title"]["kicker"] == "अध्याय 1 · पाठ 1"
    assert items["end"]["next"]["label"] == "अगला पाठ" and items["end"]["next"]["title"]
    # A video outside a numbered course keeps its cards as they were.
    smoke = load(build.HERE / "examples/smoke.yaml")
    other = {i["key"]: i for i in build._overlay_spec(smoke, "en")["items"]}
    assert other["title"]["kicker"] is None and other["end"]["next"] is None
    # The place is part of what the film is made from: another next lesson, another film.
    before = build.fingerprint(script, None)
    moved = {"en": {"kicker": "Chapter 1 · Lesson 1", "next": {"label": "Next", "title": "Another lesson"}}}
    monkeypatch.setattr(build, "series", lambda *_a, **_k: moved)
    assert build.fingerprint(script, None) != before
