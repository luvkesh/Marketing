"""Motion scenes (FORMAT.md, "Motion scenes"): what each template needs, its text in one
language, and the pictures it uses. motion/motion.js draws them; motion.mjs films them.

A scene's `motion.data` is the template's fields. Any text is a language map ({en, hi}), the
same as everywhere else in a script; `line: N` on an element makes it appear as line N starts
(owner, 2026-12-21: what is said and shown in sync).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

STORY_DIR = Path(__file__).resolve().parents[1] / "assets/story"  # sets, people and things of acted scenes
# The app's own 3D objects, for a scene's small things: `art: icon-receipt`.
ICONS_DIR = Path(__file__).resolve().parents[3] / "apps/web/public/art/icons"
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
    "story": (set(), {"cast": {"art", "x", "y", "h"}, "words": set(), "fx": {"fx"}}),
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
    "cast": 16,
    "words": 14,
    "fx": 24,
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
    # story
    "set",
    "art",
    "with",
    "enter",
    "idle",
    "do",
    "fx",
    "style",
    "at",
    "to",
    "color",
    "prefix",
    "suffix",
}

# What an acted scene may use (motion/story.js).
WORD_KINDS = {"line", "bubble", "stamp", "count", "card", "sign"}
EFFECTS = {
    "coins",
    "burst",
    "dust",
    "confetti",
    "steam",
    "spot",
    "arrow",
    "posts",
    "beam",
    "quake",
    "dial",
    "lamp",
    "paint",
}
ENTRANCES = {"fade", "rise", "left", "right", "pop", "drop"}
ACTS = {"move", "hop", "shake", "tilt", "swing", "swap", "flip", "dim", "light", "glow", "strain", "leave"}
SHAPES = ("tall", "square", "narrow")  # a part may stand elsewhere in a narrower film

# A moment is written as the line it belongs to, and the word that is being said then:
# `line: 1`, `word: {en: "wrong", hi: "ग़लत"}`, `after: 0.3`. These keys hold a second moment.
MOMENTS = {"until": "out", "choose": "choose", "gone": "gone"}
# How long the voice rests at a mark, in letters.
RESTS = {".": 7, "!": 7, "?": 7, "।": 7, ",": 3.5, ":": 4}


class Said(NamedTuple):
    """A spoken line: its start and length, its words, and when each is said (mosvideo/pace.py)."""

    start: float
    length: float
    text: str
    at: Sequence[tuple[int, float]] = ()


Spoken = Sequence[Said]


def moment(cue: dict[str, Any], lines: Spoken, lang: str) -> float:
    """The second a cue stands for: when its word is said in the take; with no take, how far into
    the line the word comes, by its letters."""
    start, length, text, heard = lines[cue.get("line", 0)]
    into = 0.0
    if said := cue.get("word"):
        word = said[lang] if isinstance(said, dict) else said
        at = text.lower().find(word.lower())
        if at < 0:
            raise ValueError(f"{word!r} is not said in line {cue.get('line', 0)} ({lang})")
        # The takes are trimmed, so the last mark has no rest after it.
        weight = [1 + RESTS.get(c, 0) for c in text.rstrip(".!?।")]
        into = length * sum(weight[:at]) / sum(weight)
        if heard:
            into = max(t for i, t in heard if i <= at)
    return float(round(start + into + float(cue.get("after", 0.0)), 3))


def timed(data: Any, lines: Spoken, lang: str) -> Any:
    """The data with every moment turned into seconds: `t` when a thing comes or acts, `out`
    when it goes."""
    if isinstance(data, list):
        return [timed(v, lines, lang) for v in data]
    if not isinstance(data, dict) or is_text(data):
        return data
    out = {}
    for k, v in data.items():
        if k in MOMENTS and isinstance(v, dict):
            out[MOMENTS[k]] = moment(v, lines, lang)
        elif k not in ("line", "word", "after"):
            out[k] = timed(v, lines, lang)
    if any(k in data for k in ("line", "word", "after")):
        out["t"] = moment(data, lines, lang)
    return out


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


def arts(data: dict[str, Any]) -> list[str]:
    """The pictures an acted scene needs (assets/story/<name>.webp)."""
    names = [f"set-{data['set']}"] if data.get("set") else []
    for a in data.get("cast") or []:
        names += [a["art"], *(x["art"] for x in a.get("acts") or [] if "art" in x)]
    for f in data.get("fx") or []:
        names += [f["post"][k] for k in ("art", "with") if k in f.get("post", {})]
    return list(dict.fromkeys(names))


def art_path(name: str) -> Path:
    if name.startswith("icon-"):
        return ICONS_DIR / f"{name.removeprefix('icon-')}.webp"
    return STORY_DIR / f"{name}.webp"


def photo_path(name: str) -> Path:
    return PHOTOS_DIR / f"{name}.jpg"


def _said(data: Any, where: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every moment in the data that waits for a word, with where it is."""
    if isinstance(data, dict) and not is_text(data):
        if "word" in data:
            yield where, data
        for k, v in data.items():
            yield from _said(v, f"{where}.{k}" if where else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _said(v, f"{where}[{i}]")


def _outs(data: Any, where: str = "") -> Iterator[str]:
    """Where a part is told to go with `out: {line: ...}`, which nothing reads: a thing written
    so stayed up for the whole scene. `until` holds that moment."""
    if isinstance(data, dict):
        if isinstance(data.get("out"), dict):
            yield where
        for k, v in data.items():
            yield from _outs(v, f"{where}.{k}" if where else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _outs(v, f"{where}[{i}]")


def story_problems(data: dict[str, Any], lines: Sequence[dict[str, str]]) -> list[str]:
    """What would leave an acted scene without a picture, or with something that never happens."""
    out: list[str] = []
    for name in arts(data):
        if not art_path(name).exists():
            out.append(f"no picture {name!r} in {art_path(name).parent.name}")
    for i, a in enumerate(data.get("cast") or []):
        if a.get("enter", "rise") not in ENTRANCES:
            out.append(f"cast[{i}] enters by {a['enter']!r}: one of {', '.join(sorted(ENTRANCES))}")
        for part in (a, *(a[s] for s in SHAPES if s in a)):
            for x in part.get("acts") or []:
                if x.get("do") not in ACTS:
                    out.append(f"cast[{i}] acts by {x.get('do')!r}: one of {', '.join(sorted(ACTS))}")
                elif x["do"] == "swap" and "art" not in x:
                    out.append(f"cast[{i}] swap needs art")
    for i, w in enumerate(data.get("words") or []):
        if w.get("kind", "line") not in WORD_KINDS:
            out.append(f"words[{i}] of kind {w['kind']!r}: one of {', '.join(sorted(WORD_KINDS))}")
        if w.get("kind") == "count" and "to" not in w:
            out.append(f"words[{i}] count needs to")
        if w.get("kind") != "count" and "text" not in w:
            out.append(f"words[{i}] needs text")
    for i, f in enumerate(data.get("fx") or []):
        if f.get("fx") not in EFFECTS:
            out.append(f"fx[{i}] is {f.get('fx')!r}: one of {', '.join(sorted(EFFECTS))}")
    if not data.get("set"):
        out.append("a story needs set, the place it happens in")
    out += [f"{where}: write until, not out, for the moment it goes" for where in _outs(data)]
    for where, cue in _said(data):
        line, word = cue.get("line", 0), cue["word"]
        if not is_text(word):
            out.append(f"{where}: word needs a language map ({{en: ..., hi: ...}})")
        elif 0 <= line < len(lines):
            for lang, spoken in lines[line].items():
                if word.get(lang, "").lower() not in spoken.lower() or not word.get(lang):
                    out.append(f"{where}: {word.get(lang)!r} is not said in line {line} ({lang})")
    return out


def problems(
    template: str, data: dict[str, Any], n_lines: int, lines: Sequence[dict[str, str]] = ()
) -> list[str]:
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
    if template == "story":
        out += story_problems(data, lines)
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
