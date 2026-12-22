"""The course outline (``course.yaml``), read once.

The Academy holds courses; a course is chapters (``modules`` in the file) in order, and a
chapter is lessons in order. Every lesson has a level and three or more tags (Academy scope
v3, 2026-12-21: search by topic, difficulty and tag). A tag is an id from the file's ``tags``
list, with a label and aliases (synonyms, acronyms, Hindi spellings) that find the same
lessons. Learning paths are ordered lesson ids across chapters.

A lesson of the scope v3 plan is also a class to act on (owner, 2026-12-22: "a new-age class
of how to work things out with AI"): besides its video it carries a workbook, four texts in
every language the lesson is written in: the challenge, a brief to give the AI, checks to
judge the AI's answer by, and what to practise in the app.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

COURSE_FILE = Path(__file__).with_name("course.yaml")
COURSE_KEYS = {"id", "title", "summary"}
MODULE_KEYS = {"id", "course", "title", "summary", "icon", "lessons"}
LESSON_KEYS = {"id", "title", "summary", "try", "level", "tags"}
# A lesson with a workbook has all of these as well, and no other key.
WORKBOOK_KEYS = {"ref", "challenge", "brief", "review", "practice"}
LEVELS = ("beginner", "intermediate", "expert")
MIN_TAGS = 3
SOURCE_LANGUAGE = "en"
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_REF = re.compile(r"^\d{2}\.\d{2}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}$")

Text = Mapping[str, str]


@dataclass(frozen=True)
class Tag:
    id: str
    label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class WorkbookText:
    """A workbook in one language."""

    language: str
    challenge: str
    brief: str
    review: tuple[str, ...]
    practice: str


@dataclass(frozen=True)
class Workbook:
    """What makes a lesson a class: each text in every language of the lesson."""

    # The lesson's number in the scope v3 plan (docs/academy/curriculum-v3.yaml): "07.02".
    ref: str
    challenge: Text
    brief: Text
    review: tuple[Text, ...]
    practice: Text

    @property
    def languages(self) -> frozenset[str]:
        return frozenset(self.challenge)

    def said(self, language: str | None) -> WorkbookText:
        """The texts in ``language`` ("hi", "hi-IN"), or in English when the lesson is not
        written in it. Never a mix: one language for all four."""
        asked = (language or "").strip().lower().replace("_", "-").split("-")[0]
        lang = asked if asked in self.languages else SOURCE_LANGUAGE
        return WorkbookText(
            language=lang,
            challenge=self.challenge[lang],
            brief=self.brief[lang],
            review=tuple(check[lang] for check in self.review),
            practice=self.practice[lang],
        )


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    summary: str
    try_segment: str
    level: str
    tags: tuple[str, ...]
    workbook: Workbook | None = None

    @property
    def video_id(self) -> str:
        return f"academy-{self.id}"


@dataclass(frozen=True)
class Module:
    """A chapter of a course."""

    id: str
    course: str
    title: str
    summary: str
    icon: str
    lessons: tuple[Lesson, ...]


@dataclass(frozen=True)
class Place:
    """Where a lesson sits in its course: "lesson 7 of 48, chapter 4"."""

    lesson: Lesson
    module: Module
    # Both count from 1 within the course.
    chapter: int
    position: int


@dataclass(frozen=True)
class Course:
    id: str
    title: str
    summary: str
    modules: tuple[Module, ...]
    places: tuple[Place, ...]

    @property
    def lesson_ids(self) -> frozenset[str]:
        return frozenset(p.lesson.id for p in self.places)


@dataclass(frozen=True)
class LearningPath:
    id: str
    title: str
    summary: str
    lessons: tuple[str, ...]


@dataclass(frozen=True)
class Outline:
    courses: tuple[Course, ...]
    tags: tuple[Tag, ...]
    paths: tuple[LearningPath, ...]


def _text(value: Any, where: str) -> dict[str, str]:
    """One text in each language: ``{en: ..., hi: ...}``, English always among them."""
    if not isinstance(value, dict) or SOURCE_LANGUAGE not in value:
        raise ValueError(f"course.yaml {where}: needs a text per language, English among them")
    for lang, said in value.items():
        if not isinstance(lang, str) or not _LANGUAGE.match(lang):
            raise ValueError(f"course.yaml {where}: {lang!r} is not a language code")
        if not isinstance(said, str) or not said.strip():
            raise ValueError(f"course.yaml {where}: the {lang} text is empty")
    return {str(lang): str(said).strip() for lang, said in value.items()}


def _workbook(x: dict[str, Any]) -> Workbook:
    where = f"lesson {x['id']}"
    if not isinstance(x["ref"], str) or not _REF.match(x["ref"]):
        raise ValueError(f"course.yaml {where}: ref {x['ref']!r} is not like '07.02'")
    if not isinstance(x["review"], list) or not x["review"]:
        raise ValueError(f"course.yaml {where}: review needs one check or more")
    book = Workbook(
        ref=x["ref"],
        challenge=_text(x["challenge"], f"{where} challenge"),
        brief=_text(x["brief"], f"{where} brief"),
        review=tuple(_text(check, f"{where} review {n}") for n, check in enumerate(x["review"], 1)),
        practice=_text(x["practice"], f"{where} practice"),
    )
    # A lesson read in Hindi is Hindi throughout: no text may lack a language another has.
    for part in (book.brief, *book.review, book.practice):
        if set(part) != set(book.challenge):
            raise ValueError(
                f"course.yaml {where}: every text needs the same languages "
                f"({sorted(book.challenge)} and {sorted(part)} differ)"
            )
    return book


def _lesson(x: dict[str, Any], tag_ids: set[str]) -> Lesson:
    # A comma in an unquoted flow-map title splits it into a stray key.
    if set(x) not in (LESSON_KEYS, LESSON_KEYS | WORKBOOK_KEYS):
        raise ValueError(f"course.yaml lesson {x.get('id')}: keys {sorted(x)}")
    if not isinstance(x["id"], str) or not _ID.match(x["id"]):
        raise ValueError(f"course.yaml lesson {x['id']!r}: an id is lower-case words and dashes")
    if x["level"] not in LEVELS:
        raise ValueError(
            f"course.yaml lesson {x['id']}: level {x['level']!r} is not one of {LEVELS}"
        )
    tags = tuple(x["tags"])
    if len(tags) < MIN_TAGS or len(set(tags)) != len(tags):
        raise ValueError(f"course.yaml lesson {x['id']}: needs {MIN_TAGS} or more different tags")
    unknown = sorted(set(tags) - tag_ids)
    if unknown:
        raise ValueError(f"course.yaml lesson {x['id']}: unknown tags {unknown}")
    return Lesson(
        x["id"],
        x["title"],
        x["summary"],
        x["try"],
        x["level"],
        tags,
        _workbook(x) if "ref" in x else None,
    )


def _module(m: dict[str, Any], tag_ids: set[str], course_ids: set[str]) -> Module:
    if set(m) != MODULE_KEYS:
        raise ValueError(f"course.yaml module {m.get('id')}: keys {sorted(m)}")
    if m["course"] not in course_ids:
        raise ValueError(f"course.yaml module {m['id']}: no course {m['course']!r}")
    if not m["lessons"]:
        raise ValueError(f"course.yaml module {m['id']}: has no lessons")
    return Module(
        m["id"],
        m["course"],
        m["title"],
        m["summary"],
        m["icon"],
        tuple(_lesson(x, tag_ids) for x in m["lessons"]),
    )


def _course(c: dict[str, Any], modules: tuple[Module, ...]) -> Course:
    own = tuple(m for m in modules if m.course == c["id"])
    if not own:
        raise ValueError(f"course.yaml course {c['id']}: has no modules")
    places: list[Place] = []
    for chapter, m in enumerate(own, 1):
        for lesson in m.lessons:
            places.append(Place(lesson, m, chapter, len(places) + 1))
    return Course(c["id"], c["title"], c["summary"], own, tuple(places))


@cache
def outline() -> Outline:
    data = yaml.safe_load(COURSE_FILE.read_text(encoding="utf-8"))
    tags = tuple(
        Tag(k, v["label"], tuple(str(a) for a in v.get("aliases", [])))
        for k, v in data["tags"].items()
    )
    seen: dict[str, str] = {}
    for t in tags:
        for name in (t.label, *t.aliases):
            key = "".join(ch for ch in name.casefold() if ch.isalnum())
            if key in seen and seen[key] != t.id:
                raise ValueError(f"course.yaml tags {seen[key]} and {t.id} share the name {name!r}")
            seen[key] = t.id
    tag_ids = {t.id for t in tags}

    for c in data["courses"]:
        if set(c) != COURSE_KEYS:
            raise ValueError(f"course.yaml course {c.get('id')}: keys {sorted(c)}")
    course_ids = [c["id"] for c in data["courses"]]
    if not course_ids or len(course_ids) != len(set(course_ids)):
        raise ValueError("course.yaml: needs courses, each id used once")
    modules = tuple(_module(m, tag_ids, set(course_ids)) for m in data["modules"])
    module_ids = [m.id for m in modules]
    if len(module_ids) != len(set(module_ids)):
        raise ValueError("course.yaml: a module id is used twice")
    ids = [lesson.id for m in modules for lesson in m.lessons]
    if len(ids) != len(set(ids)):
        raise ValueError("course.yaml: a lesson id is used twice")
    refs = [x.workbook.ref for m in modules for x in m.lessons if x.workbook]
    if len(refs) != len(set(refs)):
        raise ValueError("course.yaml: a lesson ref is used twice")
    courses = tuple(_course(c, modules) for c in data["courses"])

    paths = tuple(
        LearningPath(p["id"], p["title"], p["summary"], tuple(p["lessons"]))
        for p in data.get("paths") or []
    )
    for p in paths:
        missing = sorted(set(p.lessons) - set(ids))
        if missing:
            raise ValueError(f"course.yaml path {p.id}: no lessons {missing}")
    return Outline(courses, tags, paths)


def courses() -> tuple[Course, ...]:
    return outline().courses


def modules() -> tuple[Module, ...]:
    """Every chapter, course by course."""
    return tuple(m for c in courses() for m in c.modules)


def lesson_ids() -> frozenset[str]:
    return frozenset(lesson.id for m in modules() for lesson in m.lessons)


def find(lesson_id: str) -> tuple[Course, Place] | None:
    """A lesson's course and its place in it."""
    for c in courses():
        for p in c.places:
            if p.lesson.id == lesson_id:
                return c, p
    return None


def can_open(lesson: Lesson, filmed: frozenset[str] | set[str]) -> bool:
    """Whether a lesson has something to open: its video, or a workbook to work through
    while the video is being made. ``filmed`` is the ids of the lessons whose video exists."""
    return lesson.id in filmed or lesson.workbook is not None


def next_unfinished(
    c: Course, done: frozenset[str] | set[str], filmed: frozenset[str] | set[str]
) -> Place | None:
    """Where to continue: the first lesson in order that is not finished and can be opened.
    None once the course is finished, or while nothing that is left can be opened."""
    return next(
        (p for p in c.places if p.lesson.id not in done and can_open(p.lesson, filmed)), None
    )


def neighbours(
    c: Course, place: Place, filmed: frozenset[str] | set[str]
) -> tuple[Place | None, Place | None]:
    """The lessons before and after this one that can be opened."""
    at = place.position - 1
    before = next((p for p in reversed(c.places[:at]) if can_open(p.lesson, filmed)), None)
    after = next((p for p in c.places[at + 1 :] if can_open(p.lesson, filmed)), None)
    return before, after
