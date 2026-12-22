"""Where an Academy lesson stands in its course: the line over its title ("Chapter 7 ·
Lesson 2") and the lesson its end card points to. Read from the app's own course file, so
the films and the Academy page agree (owner, 2026-12-22: "it should feel like a complete
course", "the user should look forward to finish all of them in 1 go").

Only a lesson with a `ref` ("07.02", its number in the plan) has a place: the number stays
the same when lessons are added to the course later, so a film that was posted does not
start to say the wrong thing."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parents[1]
COURSE = HERE.parents[1] / "apps/api/src/mos/academy/course.yaml"
PREFIX = "academy-"
# The words of the two lines, per language. A language without them gets no lines.
WORDS: dict[str, tuple[str, str]] = {
    "en": ("Chapter {chapter} · Lesson {lesson}", "Next"),
    "hi": ("अध्याय {chapter} · पाठ {lesson}", "अगला पाठ"),
}


@lru_cache(maxsize=4)
def _lessons(course_file: Path) -> list[tuple[str, str, str]]:
    """Every lesson that has a ref, in the order its course is learned: (course, id, ref)."""
    data = yaml.safe_load(course_file.read_text(encoding="utf-8"))
    order = [c["id"] for c in data.get("courses", [])]
    found = [
        (str(m.get("course", "")), str(lesson["id"]), str(lesson["ref"]))
        for m in data.get("modules", [])
        for lesson in m.get("lessons", [])
        if lesson.get("ref")
    ]
    # Courses in the order the Academy shows them; within one, the file's order.
    return sorted(found, key=lambda x: order.index(x[0]) if x[0] in order else len(order))


def _title(lesson_id: str, lang: str, scripts: Path) -> str | None:
    """The title of a lesson's film in one language, when its script is written."""
    path = scripts / f"{PREFIX}{lesson_id}.yaml"
    if not path.exists():
        return None
    title = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("title") or {}
    return title.get(lang) if isinstance(title, dict) else None


def series(
    script_id: str, languages: list[str], course_file: Path = COURSE, scripts: Path | None = None
) -> dict[str, dict[str, Any]]:
    """{lang: {"kicker": ..., "next": {"label", "title"} or None}} for a lesson of a numbered
    course, and {} for any other video."""
    if not script_id.startswith(PREFIX) or not course_file.exists():
        return {}
    lessons = _lessons(course_file)
    lesson_id = script_id.removeprefix(PREFIX)
    at = next((i for i, x in enumerate(lessons) if x[1] == lesson_id), None)
    if at is None:
        return {}
    course, _, ref = lessons[at]
    chapter, _, number = ref.partition(".")
    if not (chapter.isdigit() and number.isdigit()):
        return {}
    after = lessons[at + 1] if at + 1 < len(lessons) and lessons[at + 1][0] == course else None
    out: dict[str, dict[str, Any]] = {}
    for lang in languages:
        if lang not in WORDS:
            continue
        line, label = WORDS[lang]
        title = _title(after[1], lang, scripts or HERE / "scripts") if after else None
        out[lang] = {
            "kicker": line.format(chapter=int(chapter), lesson=int(number)),
            "next": {"label": label, "title": title} if title else None,
        }
    return out
