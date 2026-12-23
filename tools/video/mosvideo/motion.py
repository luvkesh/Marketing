"""Motion scenes (FORMAT.md, "Motion scenes"): what each template needs, its text in one
language, and the pictures it uses. motion/motion.js draws them; motion.mjs films them.

A scene's `motion.data` is the template's fields. Any text is a language map ({en, hi}), the
same as everywhere else in a script; `line: N` on an element makes it appear as line N starts
(owner, 2026-12-21: what is said and shown in sync).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

PHOTOS_DIR = Path(__file__).resolve().parents[1] / "assets/photos"
DRAWN = {"beach", "hills", "city", "desert"}  # scenes motion.js draws when there is no photo
FORMATS = {"reel", "short", "story", "carousel", "post", "chat", "search", "inbox"}

# template -> (fields it must have, list fields and what each item must have)
TEMPLATES: dict[str, tuple[set[str], dict[str, set[str]]]] = {
    "kinetic": (set(), {"lines": {"text"}}),
    "stat": ({"value", "label", "source"}, {"bars": {"label", "value"}}),
    "chart": ({"title", "points", "source"}, {"points": {"x", "y"}}),
    "compare": ({"left", "right"}, {}),
    "flow": ({"title"}, {"steps": {"title"}}),
    "checklist": ({"title"}, {"items": {"text"}}),
    "quote": ({"text", "who", "role", "source"}, {}),
    "phone": ({"platform", "format"}, {"callouts": {"text"}}),
}
LIST_MIN = {"lines": 1, "steps": 2, "items": 2, "points": 2}
LIST_MAX = {
    "lines": 4,
    "steps": 5,
    "items": 6,
    "points": 12,
    "bars": 5,
    "callouts": 4,
    "slides": 5,
    "messages": 6,
}
# Fields that are not shown as words (a language map is never expected there).
# Words that stay as written in every language: names, handles, web addresses, counts.
AS_WRITTEN = {"source", "handle", "url", "who", "likes", "comments_count", "shares", "time", "value_text"}
PLAIN = {
    "line",
    "value",
    "y",
    "index",
    "decimals",
    "best",
    "accent_none",
    "small",
    "big",
    "top",
    "side",
    "kind",
    "format",
    "platform",
    "image",
    "icon",
    "brand",
    "numbers",
    "from",
    "tone",
}


def is_text(v: Any) -> bool:
    return (
        isinstance(v, dict) and bool(v) and all(isinstance(k, str) and len(k) == 2 for k in v) and "en" in v
    )


def text_fields(data: Any, where: str = "") -> Iterator[tuple[str, dict[str, str]]]:
    """Every language map in the data, with where it is (for 'no hi text' problems)."""
    if is_text(data):
        yield where, data
    elif isinstance(data, dict):
        for k, v in data.items():
            yield from text_fields(v, f"{where}.{k}" if where else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from text_fields(v, f"{where}[{i}]")


def _plain_strings(data: Any, where: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(data, dict) and not is_text(data):
        for k, v in data.items():
            at = f"{where}.{k}" if where else k
            if isinstance(v, str) and k not in PLAIN and k not in AS_WRITTEN:
                yield at, v
            else:
                yield from _plain_strings(v, at)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _plain_strings(v, f"{where}[{i}]")


def localize(data: Any, lang: str) -> Any:
    """The data with every language map replaced by its text in `lang`."""
    if is_text(data):
        return data[lang]
    if isinstance(data, dict):
        return {k: localize(v, lang) for k, v in data.items()}
    if isinstance(data, list):
        return [localize(v, lang) for v in data]
    return data


def lines_used(data: Any) -> list[int]:
    out: list[int] = []
    if isinstance(data, dict):
        if isinstance(data.get("line"), int):
            out.append(data["line"])
        for k, v in data.items():
            if k != "line":
                out += lines_used(v)
    elif isinstance(data, list):
        for v in data:
            out += lines_used(v)
    return out


def icons(template: str, data: dict[str, Any]) -> list[str]:
    names: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, dict) and not is_text(v):
            if isinstance(v.get("icon"), str):
                names.append(v["icon"])
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(data)
    if template == "phone":
        names.append(f"brand:{data.get('platform')}")
        if data.get("format") == "search":
            names.append("brand:google")
    if template == "quote" and data.get("brand"):
        names.append(f"brand:{data['brand']}")
    return list(dict.fromkeys(names))


def photos(data: Any) -> list[str]:
    """Photo names used (assets/photos/<name>.jpg); drawn scenes are not files."""
    out: list[str] = []
    if isinstance(data, dict) and not is_text(data):
        if isinstance(data.get("image"), str) and data["image"] not in DRAWN:
            out.append(data["image"])
        for v in data.values():
            out += photos(v)
    elif isinstance(data, list):
        for v in data:
            out += photos(v)
    return list(dict.fromkeys(out))


def photo_path(name: str) -> Path:
    return PHOTOS_DIR / f"{name}.jpg"


def problems(template: str, data: dict[str, Any], n_lines: int) -> list[str]:
    """What is wrong with one motion scene's data, as plain sentences."""
    if template not in TEMPLATES:
        return [f"no motion template {template!r}: one of {', '.join(TEMPLATES)}"]
    need, lists = TEMPLATES[template]
    out = [f"{template} needs {f}" for f in sorted(need) if f not in data]
    for name, item_need in lists.items():
        items = data.get(name)
        if items is None:
            if name in LIST_MIN:
                out.append(f"{template} needs {name}")
            continue
        if not isinstance(items, list):
            out.append(f"{name} is a list")
            continue
        if len(items) < LIST_MIN.get(name, 0) or len(items) > LIST_MAX.get(name, 99):
            out.append(
                f"{name}: {LIST_MIN.get(name, 0)} to {LIST_MAX.get(name, 99)} of them, not {len(items)}"
            )
        for i, it in enumerate(items):
            missing = [f for f in sorted(item_need) if not isinstance(it, dict) or f not in it]
            if missing:
                out.append(f"{name}[{i}] needs {', '.join(missing)}")
    if template == "compare":
        for side in ("left", "right"):
            s = data.get(side)
            if not isinstance(s, dict) or "label" not in s or "text" not in s:
                out.append(f"compare {side} needs label and text")
    if template == "phone":
        if data.get("format") not in FORMATS:
            out.append(f"phone format {data.get('format')!r}: one of {', '.join(sorted(FORMATS))}")
        if data.get("format") == "search" and "query" not in data:
            out.append("a search phone needs query")
        if data.get("format") == "chat" and not data.get("messages"):
            out.append("a chat phone needs messages")
        if data.get("format") in ("reel", "short", "story", "post") and "image" not in data:
            out.append(f"a {data.get('format')} phone needs image")
        if data.get("format") == "carousel" and len(data.get("slides") or []) < 2:
            out.append("a carousel phone needs two or more slides")
    if template == "kinetic" and n_lines > 1 and isinstance(data.get("lines"), list):
        first = [it.get("line", 0) for it in data["lines"] if isinstance(it, dict)]
        if first and min(first) > 0:
            # Owner, 2026-12-21: no empty screens. Seen in two lessons: six seconds of a kicker alone.
            out.append(
                "kinetic shows nothing but its kicker while line 0 is spoken: "
                "give one of its lines `line: 0` (or no line)"
            )
    if template == "quote" and n_lines > 1 and (data.get("line") or 0) > 0:
        # The same rule: eight seconds of a logo alone in one lesson.
        out.append(
            "quote shows nothing but its logo until its line is spoken: "
            "let it start with line 0, and give the lines before it their own scene"
        )
    if template == "chart" and isinstance(data.get("highlight"), dict):
        hi = data["highlight"].get("index")
        if not isinstance(hi, int) or not 0 <= hi < len(data.get("points") or []):
            out.append("chart highlight index is not one of its points")
    for x in lines_used(data):
        if not 0 <= x < n_lines:
            out.append(f"line {x} is past the scene's {n_lines} lines")
    for name in photos(data):
        if not photo_path(name).exists():
            out.append(
                f"no photo {name!r} in tools/video/assets/photos (or one of {', '.join(sorted(DRAWN))})"
            )
    for where, v in _plain_strings(data):
        out.append(f"{where}: shown words need a language map ({{en: ..., hi: ...}})")
    for where, t in text_fields(data):
        for lang, s in t.items():
            if not isinstance(s, str):
                out.append(f"{where}: {lang} text is not text")
    return out
