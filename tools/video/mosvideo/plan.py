"""Timing for one language: when each line is spoken and when each recorded step happens.

Every language gets its own plan, because the same line runs longer or shorter in another
language. Steps tied to a line (`line: N`) happen as that line starts, or as its `word` is
said; the others are spread evenly between them. A scene grows if its steps need more room
than its lines give.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mosvideo import motion
from mosvideo.script import Scene, Script

INTRO_MIN = 3.6
OUTRO = 4.0
LEAD = 0.55  # silence at the start of a scene
# Between two lines of a scene: longer than between two sentences, as a new thought is (owner,
# 2026-12-27: "not enough gaps even between 2 sentences. No pauses").
GAP = 0.9
TAIL = 1.2  # after a scene's last line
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
ZOOM_HOLD = 2.0  # from a zoom in to the next step
MOTION_MIN = 4.0  # a motion scene has time to build, however short its words


def typing_time(text: str) -> float:
    return min(2.4, 0.35 + 0.055 * len(text))


@dataclass
class LineCue:
    start: float
    dur: float
    text: str
    # Where each word starts in the text and when it is said (mosvideo/pace.py), once there is a take.
    said: tuple[tuple[int, float], ...] = ()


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
    intro_start: float = 0.0  # later than 0 when the film opens in the middle of its story


def due(ev: dict[str, Any], lines: list[LineCue], lang: str) -> float | None:
    """When a tied step should happen: just after its line starts, or as its word is said."""
    n: int | None = ev.get("line")
    if n is None or n >= len(lines):
        return None
    if not ev.get("word"):
        return lines[n].start + 0.35
    said = [motion.Said(c.start, c.dur, c.text, c.said) for c in lines]
    return motion.moment({"line": n, "word": ev["word"]}, said, lang)


def _place_events(
    rec: dict[str, Any], lines: list[LineCue], start: float, end: float, lang: str
) -> tuple[list[EventCue], float]:
    events = rec.get("events", [])
    if not events:
        return [], end
    anchors = [due(ev, lines, lang) for ev in events]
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
    after_zoom = 0.0
    for ev, t in zip(events, times, strict=True):
        # After a zoom: time to see it, and for the camera to follow if this step is elsewhere;
        # after a zoom out, for the camera to get back.
        need = max(MIN_APART.get(ev["do"], 0.8), after_zoom)
        after_zoom = 0.0
        if ev["do"] == "zoom":
            after_zoom = ZOOM_HOLD if (ev.get("scale") or 1.6) > 1 else 1.0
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


SYNC_SLACK = 0.45  # how far after its line's start a tied step may land


def late_steps(lines: list[LineCue], events: list[EventCue], lang: str) -> list[tuple[int, float]]:
    """(line, seconds late) for each line whose first tied step lands later than it allows."""
    late = []
    seen: set[int] = set()
    for cue in events:
        n = cue.ev.get("line")
        at = due(cue.ev, lines, lang)
        if n is None or at is None or n in seen:
            continue
        seen.add(n)
        by = cue.t - (at + SYNC_SLACK)
        if by > 0.01:
            late.append((n, by + 0.05))
    return late


def sync_problems(p: Plan) -> list[str]:
    """Steps that land before their line is spoken, or after it has ended."""
    problems = []
    for sp in p.scenes:
        firsts = dict(reversed([(c.ev.get("line"), c.t) for c in sp.events]))
        for cue in sp.events:
            n = cue.ev.get("line")
            if n is None or n >= len(sp.lines):
                continue
            line = sp.lines[n]
            where = f"{p.lang} {sp.scene.id} step {cue.ev.get('step')} ({cue.ev['do']})"
            if cue.t < line.start - 0.05:
                problems.append(f"{where} comes before line {n}")
            elif cue.t > line.start + line.dur and cue.t > firsts[n] + 0.05:
                problems.append(f"{where} comes after line {n} has ended: give it the next line")
            elif (
                cue.t > (due(cue.ev, sp.lines, p.lang) or 0.0) + SYNC_SLACK + 0.06
                and cue.t <= firsts[n] + 0.05
            ):
                problems.append(f"{where} is late for line {n}")
    return problems


def card_reveals(sp: ScenePlan) -> list[float]:
    """When each point of a card scene appears: with its line (`line: N`), point i with line
    i when a card has as many points as lines, and otherwise spread over the lines. Never
    before the point above it (owner, 2026-12-21: what is said and shown in sync)."""
    card = sp.scene.card
    n = len(card.points) if card else 0
    if not n or card is None:
        return []
    span = max(0.6, (sp.lines[-1].start + sp.lines[-1].dur - 0.4) - (sp.start + 0.6)) if sp.lines else 0.6
    even = [sp.start + 0.6 + span * i / n for i in range(n)]
    tied = list(card.point_lines) + [None] * (n - len(card.point_lines))
    if all(x is None for x in tied) and len(sp.lines) == n:
        tied = list(range(n))
    out: list[float] = []
    for i in range(n):
        line = tied[i]
        t = sp.lines[line].start + 0.1 if line is not None and line < len(sp.lines) else even[i]
        out.append(max(t, out[-1] + 0.3) if out else max(t, sp.start + 0.4))
    return out


def plan(
    script: Script,
    lang: str,
    durations: dict[str, list[float]],
    title_dur: float,
    rec: dict[str, Any] | None,
    said: dict[str, list[list[tuple[int, float]]]] | None = None,
    rests: dict[str, dict[int, float]] | None = None,
) -> Plan:
    """durations: scene id -> length in seconds of each spoken line in this language.
    said: scene id -> when each word of each line is said, where the takes were listened to.
    rests: scene id -> extra silence before a line, or (one past the last) before the scene ends."""
    recs = {s["id"]: s for s in (rec or {}).get("scenes", [])}

    def title_card(at: float) -> tuple[LineCue, float]:
        # A film that has already caught its viewer keeps its title short.
        lead, rest = (0.9, 1.0) if at == 0 else (0.55, 0.6)
        shown = max(INTRO_MIN if at == 0 else 0.0, lead + title_dur + rest)
        return LineCue(at + lead, title_dur, script.title[lang]), at + shown

    t = intro_start = 0.0
    title_line, intro_end = title_card(0.0)
    if script.title_after is None:
        t = intro_end
    scenes: list[ScenePlan] = []
    for ci, chapter in enumerate(script.chapters):
        for si, scene in enumerate(chapter.scenes):
            start = t
            r = recs.get(scene.id)
            more = (rests or {}).get(scene.id, {})
            waits = [more.get(li, 0.0) for li in range(len(scene.say))]  # extra silence before each line
            for _ in range(4 * len(scene.say) + 4):
                cur = start + LEAD
                lines: list[LineCue] = []
                for li, line in enumerate(scene.say):
                    cur += waits[li]
                    d = durations[scene.id][li]
                    at = said[scene.id][li] if said and scene.id in said else ()
                    lines.append(LineCue(cur, d, line.texts()[lang], tuple(at)))
                    cur += d + GAP
                end = cur - GAP + TAIL + more.get(len(scene.say), 0.0)
                if scene.type == "card":
                    end = max(end, start + 2.0 + 0.8 * len(scene.card.points if scene.card else []))
                if scene.type == "motion":
                    end = max(end, start + MOTION_MIN)
                events: list[EventCue] = []
                if scene.type != "app" or r is None:
                    break
                events, end = _place_events(r, lines, start, end, lang)
                # A step tied to a line happens as the line starts. When the steps before it
                # need longer, the line waits for it, so the words never run ahead of the
                # picture (owner, 2026-12-21: spoken and on-screen "out of sync").
                late = late_steps(lines, events, lang)
                if not late:
                    break
                li, by = late[0]
                waits[li] += by
            scenes.append(ScenePlan(scene, ci, si == 0, start, end, lines, events, r))
            t = end
            if scene.id == script.title_after:
                intro_start = t
                title_line, t = title_card(t)
                intro_end = t
    return Plan(lang, title_line, intro_end, scenes, t, t + OUTRO, intro_start)
