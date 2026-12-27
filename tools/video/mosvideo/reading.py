"""Words on screen keep step with the voice, and stay long enough to be read.

Owner, 2026-12-27: a card "appears after the line has already been spoken and it disappears a
few seconds later only". A moment in a script is tied to a word, but the voice decides when
the word comes, so this can only be seen once the takes are there (mosvideo/build.py asks it
of every film, in every shape).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from mosvideo.motion import SHAPES, Said, Spoken, localize

LATE = 0.7  # seconds after its words were said, words on screen are late
FIRST = 0.6  # seconds to find a text with the eyes
A_WORD = 0.24  # and to read a word of it (250 words a minute)
SHORT = 0.9  # the least any words are shown, a single one too
LONGEST = 1.5  # the voice waits no longer than this for a reader


def _bare(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def needs(text: str) -> float:
    """Seconds a viewer needs to find and read some words."""
    return max(SHORT, FIRST + A_WORD * len(text.split()))


def _said_at(words: list[str], lines: Spoken, before: float) -> float | None:
    """When the voice last began to say these words in a row, up to a moment."""
    found = None
    for line in lines:
        spoken = [(w, t) for i, t in line.at for w in _bare(line.text[i:].split(maxsplit=1)[0])[:1]]
        for i in range(len(spoken) - len(words) + 1):
            if [w for w, _ in spoken[i : i + len(words)]] == words:
                at = line.start + spoken[i][1]
                if at <= before + 0.05 and (found is None or at > found):
                    found = at
    return found


def _words(data: dict[str, Any], end: float, lang: str) -> Iterator[tuple[int, dict[str, Any], str, float]]:
    """The words of an acted scene whose moments are in seconds, in each shape: which one, as it
    is in that shape, its text, and how many seconds it is there too short."""
    for shape in ("wide", *SHAPES[:2]):
        for i, w in enumerate(localize(data, lang).get("words") or []):
            part = {**w, **w.get(shape, {})}
            text = " ".join(str(part[k]) for k in ("text", "label", "note") if part.get(k))
            if not text or part.get("kind") in ("tag", "sign"):
                continue
            need = needs(text)
            if part.get("kind") == "bubble":  # read while it is being written
                typed = float(part.get("dots", 0.5)) + float(part.get("dur", 1.6))
                need = max(need, typed + 0.5)
            yield i, part, text, need - (float(part.get("out", end)) - float(part.get("t", 0.3)))


def waits(raw: dict[str, Any], data: dict[str, Any], lines: int, end: float, lang: str) -> dict[int, float]:
    """The silence some words need to be read: before the line they go with, or (`lines`, one
    past the last) before the scene ends. Words that go in the middle of a line cannot wait."""
    out: dict[int, float] = {}
    for i, _, _, short in _words(data, end, lang):
        until = raw["words"][i].get("until")
        line = lines if until is None else None if "word" in until else int(until.get("line", 0))
        if line is not None and short > 0:
            out[line] = max(out.get(line, 0.0), min(short, LONGEST))
    return out


def problems(data: dict[str, Any], lines: list[Said], end: float, lang: str) -> list[str]:
    """What cannot be read, or comes after it was said, in an acted scene whose moments are in
    seconds."""
    out: list[str] = []
    for _, part, text, short in _words(data, end, lang):
        name, t = f'"{text[:40]}"', float(part.get("t", 0.3))
        if short > 0.15:
            there = float(part.get("out", end)) - t
            out.append(f"{name} is there for {there:.1f} s, and takes {there + short:.1f} s to read")
        # A card with a note shows an answer as well: it comes when that is given.
        begins = [] if part.get("note") else _bare(str(part.get("text") or part.get("label") or ""))[:3]
        if len(begins) >= 2 and (at := _said_at(begins, lines, t)) is not None and t - at > LATE:
            out.append(f"{name} comes {t - at:.1f} s after its words are said")
    return list(dict.fromkeys(out))
