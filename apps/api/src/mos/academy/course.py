"""The course outline (``course.yaml``), read once.

Every lesson has a level and three or more tags (Academy scope v3, 2026-12-21: search by
topic, difficulty and tag). A tag is an id from the file's ``tags`` list, with a label and
aliases (synonyms, acronyms, Hindi spellings) that find the same lessons. Learning paths
are ordered lesson ids across modules.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

COURSE_FILE = Path(__file__).with_name("course.yaml")
LESSON_KEYS = {"id", "title", "summary", "try", "level", "tags"}
LEVELS = ("beginner", "intermediate", "expert")
MIN_TAGS = 3


@dataclass(frozen=True)
class Tag:
    id: str
    label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    summary: str
    try_segment: str
    level: str
    tags: tuple[str, ...]

    @property
    def video_id(self) -> str:
        return f"academy-{self.id}"


@dataclass(frozen=True)
class Module:
    id: str
    title: str
    summary: str
    icon: str
    lessons: tuple[Lesson, ...]


@dataclass(frozen=True)
class LearningPath:
    id: str
    title: str
    summary: str
    lessons: tuple[str, ...]


@dataclass(frozen=True)
class Course:
    modules: tuple[Module, ...]
    tags: tuple[Tag, ...]
    paths: tuple[LearningPath, ...]


def _lesson(x: dict[str, Any], tag_ids: set[str]) -> Lesson:
    # A comma in an unquoted flow-map title splits it into a stray key.
    if set(x) != LESSON_KEYS:
        raise ValueError(f"course.yaml lesson {x.get('id')}: keys {sorted(x)}")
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
    return Lesson(x["id"], x["title"], x["summary"], x["try"], x["level"], tags)


@cache
def course() -> Course:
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
    modules = tuple(
        Module(
            m["id"],
            m["title"],
            m["summary"],
            m["icon"],
            tuple(_lesson(x, tag_ids) for x in m["lessons"]),
        )
        for m in data["modules"]
    )
    ids = [lesson.id for m in modules for lesson in m.lessons]
    if len(ids) != len(set(ids)):
        raise ValueError("course.yaml: a lesson id is used twice")
    paths = tuple(
        LearningPath(p["id"], p["title"], p["summary"], tuple(p["lessons"]))
        for p in data.get("paths") or []
    )
    for p in paths:
        missing = sorted(set(p.lessons) - set(ids))
        if missing:
            raise ValueError(f"course.yaml path {p.id}: no lessons {missing}")
    return Course(modules, tags, paths)


def modules() -> tuple[Module, ...]:
    return course().modules


def lesson_ids() -> frozenset[str]:
    return frozenset(lesson.id for m in modules() for lesson in m.lessons)
