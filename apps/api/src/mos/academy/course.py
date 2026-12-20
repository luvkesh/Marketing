"""The course outline (``course.yaml``), read once."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

COURSE_FILE = Path(__file__).with_name("course.yaml")
LESSON_KEYS = {"id", "title", "summary", "try"}


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    summary: str
    try_segment: str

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


@cache
def modules() -> tuple[Module, ...]:
    data = yaml.safe_load(COURSE_FILE.read_text(encoding="utf-8"))
    for m in data["modules"]:
        for x in m["lessons"]:
            # A comma in an unquoted flow-map title splits it into a stray key.
            if set(x) != LESSON_KEYS:
                raise ValueError(f"course.yaml lesson {x.get('id')}: keys {sorted(x)}")
    return tuple(
        Module(
            m["id"],
            m["title"],
            m["summary"],
            m["icon"],
            tuple(Lesson(x["id"], x["title"], x["summary"], x["try"]) for x in m["lessons"]),
        )
        for m in data["modules"]
    )


def lesson_ids() -> frozenset[str]:
    return frozenset(lesson.id for m in modules() for lesson in m.lessons)
