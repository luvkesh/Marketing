"""Timing for one language: when each line is spoken and when each recorded step happens.

Every language gets its own plan, because the same line runs longer or shorter in another
language. Steps tied to a line (`line: N`) happen as that line starts; the others are spread
evenly between them. A scene grows if its steps need more room than its lines give.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mosvideo.script import Scene, Script

INTRO_MIN = 3.6
OUTRO = 4.0
LEAD = 0.55  # silence at the start of a scene
GAP = 0.6  # between two lines of a scene (owner, of the landing film: "a bit rushed")
TAIL = 1.0  # after a scene's last line
POINTER_MOVE = 0.75  # the pointer travels this long before a click lands
MIN_APART = {
    "click": 1.2,
    "type": 1.2,
    "select": 1.2,
    "hover": 1.0,
    "upload": 1.2,
    "goto": 1.2,
    "press": 0.8,
    "scroll": 0.9,
    "ring": 0.5,
    "zoom": 0.4,
    "wait": 0.2,
}
POINTER = {"click", "type", "select", "hover", "upload"}


def typing_time(text: str) -> float:
    return min(2.4, 0.35 + 0.055 * len(text))


@dataclass
class LineCue:
    start: float
    dur: float
    text: str


@dataclass
class EventCue:
    t: float
    ev: dict[str, Any]


@dataclass
class ScenePlan:
    scene: Scene
    chapter: int
    first_in_chapter: bool
    start: float
    end: float
    lines: list[LineCue]
    events: list[EventCue] = field(default_factory=list)
    rec: dict[str, Any] | None = None


@dataclass
class Plan:
    lang: str
    title_line: LineCue
    intro_end: float
    scenes: list[ScenePlan]
    end_start: float
    total: float


def _place_events(
    rec: dict[str, Any], lines: list[LineCue], start: float, end: float
) -> tuple[list[EventCue], float]:
    events = rec.get("events", [])
    if not events:
        return [], end
    anchors: list[float | None] = []
    for ev in events:
        n = ev.get("line")
        anchors.append(lines[n].start + 0.35 if n is not None and n < len(lines) else None)
    # Spread unanchored steps evenly between the anchors around them.
    hi = max(start + 1.0, end - 0.6)
    times: list[float] = [0.0] * len(events)
    i = 0
    while i < len(events):
        if anchors[i] is not None:
            times[i] = float(anchors[i])  # type: ignore[arg-type]
            i += 1
            continue
        j = i
        while j < len(events) and anchors[j] is None:
            j += 1
        left = times[i - 1] if i > 0 else start + 0.3
        right = float(anchors[j]) if j < len(events) else hi  # type: ignore[arg-type]
        count = j - i
        for k in range(count):
            times[i + k] = left + (right - left) * (k + 1) / (count + 1)
        i = j
    # Keep them in order and far enough apart; typing needs its own time.
    cues: list[EventCue] = []
    last = start + 0.2
    busy_until = last
    for ev, t in zip(events, times, strict=True):
        need = MIN_APART.get(ev["do"], 0.8)
        t = max(
            t,
            busy_until + (need if cues else 0.0),
            start + (POINTER_MOVE + 0.15 if ev["do"] in POINTER else 0.3),
        )
        if ev.get("before"):
            t = max(t, busy_until + 0.9)
        cues.append(EventCue(t, ev))
        busy_until = t + (typing_time(ev.get("text", "")) if ev["do"] == "type" else 0.0)
        last = busy_until
    return cues, max(end, last + 1.1)


def plan(
    script: Script, lang: str, durations: dict[str, list[float]], title_dur: float, rec: dict[str, Any] | None
) -> Plan:
    """durations: scene id -> length in seconds of each spoken line in this language."""
    recs = {s["id"]: s for s in (rec or {}).get("scenes", [])}
    t = 0.0
    title_line = LineCue(0.9, title_dur, script.title[lang])
    t = max(INTRO_MIN, 0.9 + title_dur + 1.0)
    intro_end = t
    scenes: list[ScenePlan] = []
    for ci, chapter in enumerate(script.chapters):
        for si, scene in enumerate(chapter.scenes):
            start = t
            cur = start + LEAD
            lines: list[LineCue] = []
            for li, line in enumerate(scene.say):
                d = durations[scene.id][li]
                lines.append(LineCue(cur, d, line.texts()[lang]))
                cur += d + GAP
            end = cur - GAP + TAIL
            if scene.type == "card":
                end = max(end, start + 2.0 + 0.8 * len(scene.card.points if scene.card else []))
            r = recs.get(scene.id)
            events: list[EventCue] = []
            if scene.type == "app" and r is not None:
                events, end = _place_events(r, lines, start, end)
            scenes.append(ScenePlan(scene, ci, si == 0, start, end, lines, events, r))
            t = end
    return Plan(lang, title_line, intro_end, scenes, t, t + OUTRO)
