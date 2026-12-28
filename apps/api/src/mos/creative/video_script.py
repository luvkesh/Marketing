"""A script becomes a talking video's plan (ADR-045, Starring You part 2).

The person writes what they will say; code, not a model, lays it out as shots of them
talking to camera: the first words are the hook (said and on screen), the rest is split at
sentence and comma breaks into scenes that each fit one short talking clip, and the last
sentence closes it. Every word of the script is said, in order, and nothing is added to
it. The cameras change from shot to shot so no three in a row are alike, and the captions
carry the words of the scenes, so only the hook and the ending put words on screen.

The plan then goes through the same checks as any other (``video_plan.check``): a script
too long for one video, or a hook that cannot be read in time, is told to the person
before anything is made.
"""

import math
import re
from typing import Final

from mos.creative import voices
from mos.creative.video_plan import (
    HOOK_MAX,
    MAX_HOOK_WORDS,
    MAX_SCENES,
    MAX_SECONDS,
    MIN_SECONDS,
    PACES,
    SPEAK_WPS,
    Camera,
    Ending,
    Hook,
    Narration,
    Pace,
    Scene,
    Storyboard,
    max_words,
    words,
)

MAX_SCRIPT: Final = 1_200
# The cameras a talking shot takes in turn: never three in a row the same.
TALKING_CAMERAS: Final[tuple[Camera, ...]] = ("static", "slow_push_in", "handheld", "pull_back")
VISUAL: Final = (
    "The person talks straight to camera, warm and natural, framed from the chest up, in a "
    "calm, well-lit place that suits the brand."
)
ENDING_VISUAL: Final = (
    "The person finishes speaking to camera with a small, warm smile, framed from the chest up."
)
# A little air after the words, so a line is never cut off at the end of its shot.
TAIL: Final = 0.6
_BREAK = re.compile(r"(?<=[.!?\u0964])\s+")
_COMMA = re.compile(r"(?<=[,;:\u2014])\s+")
# Where a long sentence with no comma is best cut: before a word that starts a new clause
# ("Most people buy pickle | that sat on a shelf for a year."), else before a preposition.
CLAUSE_STARTS: Final = frozenset(
    [
        "that",
        "which",
        "who",
        "where",
        "when",
        "while",
        "because",
        "so",
        "but",
        "and",
        "or",
        "if",
        "unless",
        "until",
        "although",
        "जो",
        "और",
        "कि",
        "लेकिन",
        "क्योंकि",
        "जब",
        "तो",
    ]
)
PHRASE_STARTS: Final = frozenset(
    [
        "with",
        "without",
        "for",
        "from",
        "in",
        "on",
        "at",
        "to",
        "by",
        "after",
        "before",
        "than",
        "like",
        "पर",
        "से",
        "में",
    ]
)


def _speed(pace: Pace) -> float:
    return SPEAK_WPS * voices.RATE[pace] / 100


def fits(seconds: float, pace: Pace) -> int:
    """The most spoken words a shot of ``seconds`` holds at the pace (as the checks count)."""
    return max(2, math.floor(seconds * _speed(pace)))


def _pieces(text: str, most: int) -> list[str]:
    """``text`` cut at sentence ends, then commas, then between words, into pieces of at
    most ``most`` words, in order and whole."""
    out: list[str] = []
    for sentence in _BREAK.split(text.strip()):
        if not sentence:
            continue
        if len(words(sentence)) <= most:
            out.append(sentence)
            continue
        current = ""
        for part in _COMMA.split(sentence):
            joined = f"{current} {part}".strip()
            if current and len(words(joined)) > most:
                out.append(current)
                current = part
            else:
                current = joined
        while len(words(current)) > most:
            tokens = current.split()
            cut = _cut_at(tokens, most)
            out.append(" ".join(tokens[:cut]))
            current = " ".join(tokens[cut:])
        if current:
            out.append(current)
    return out


def _cut_at(tokens: list[str], most: int) -> int:
    """How many of ``tokens`` to keep in a piece of at most ``most`` words."""

    def starts(i: int, kind: frozenset[str]) -> bool:
        return tokens[i].lower().strip("\"'(") in kind

    for kind in (CLAUSE_STARTS, PHRASE_STARTS):
        found = next((i for i in range(most, 2, -1) if starts(i, kind)), None)
        if found is not None:
            return found
    return most


def _merge(pieces: list[str], most: int) -> list[str]:
    """Neighbouring short pieces joined while they still fit one shot."""
    merged: list[str] = []
    for piece in pieces:
        if merged and len(words(f"{merged[-1]} {piece}")) <= most:
            merged[-1] = f"{merged[-1]} {piece}"
        else:
            merged.append(piece)
    return merged


def _screen(line: str, most: int) -> str:
    """The line for the screen: whole when it can be read in time, else its first phrase
    (at most ``most`` words and 80 letters)."""
    tokens = line.split()
    keep = len(tokens) if len(words(line)) <= most else _cut_at(tokens, min(most, len(tokens) - 1))
    while keep > 1 and len(" ".join(tokens[:keep])) > 80:
        keep -= 1
    return " ".join(tokens[:keep]).rstrip(",;:\u2014") or line[:80]


def _seconds(line: str, pace: Pace, low: float, high: float) -> float:
    need = len(words(line)) / _speed(pace) + TAIL
    return float(min(high, max(low, math.ceil(need * 2) / 2)))


def title_of(script: str) -> str:
    """A short name for the video: its first words."""
    tokens = " ".join(script.split()).split()
    head = " ".join(tokens[:7])
    return head if len(tokens) <= 7 else f"{head}…"


class ScriptTooLongError(ValueError):
    """The script does not fit one video of at most ``MAX_SECONDS``."""


def from_script(
    script: str,
    *,
    pace: Pace = "comfortable",
    language: str = "en-IN",
) -> tuple[Storyboard, int]:
    """The plan of a talking video that says ``script`` word for word, and its length in
    whole seconds. Raises ``ScriptTooLongError`` when it needs more scenes or seconds than one
    video holds."""
    text = " ".join(script.split())
    if len(words(text)) < 3:
        raise ValueError("a script has at least three words")
    rule = PACES[pace]
    hook_most = fits(HOOK_MAX - TAIL, pace)
    first, *rest = _pieces(text, hook_most)
    remainder = " ".join(rest)
    scene_most = fits(rule.max_shot - TAIL, pace)
    lines = _merge(_pieces(remainder, scene_most), scene_most) if remainder else []
    closing = lines.pop() if len(lines) >= 2 else None
    if not lines:
        # A very short script: the hook says it, and one scene holds the rest or a pause.
        lines = [closing] if closing else []
        closing = None
    if len(lines) > MAX_SCENES:
        raise ScriptTooLongError(f"{len(lines)} scenes; one video holds {MAX_SCENES}")
    hook_seconds = _seconds(first, pace, 2.0, HOOK_MAX)
    hook = Hook(
        kind="question" if first.rstrip().endswith("?") else "bold_claim",
        on_screen=_screen(first, min(MAX_HOOK_WORDS, max_words(hook_seconds, pace))),
        visual=VISUAL,
        seconds=hook_seconds,
        presenter=True,
        camera=TALKING_CAMERAS[0],
        text_place="upper",
        voice=first,
    )
    scenes = [
        Scene(
            visual=VISUAL,
            seconds=_seconds(line, pace, rule.min_shot, rule.max_shot),
            presenter=True,
            camera=TALKING_CAMERAS[(i + 1) % len(TALKING_CAMERAS)],
            voice=line,
        )
        for i, line in enumerate(lines)
    ] or [
        Scene(
            visual=VISUAL,
            seconds=rule.min_shot,
            presenter=True,
            camera=TALKING_CAMERAS[1],
        )
    ]
    end_line = closing
    end_seconds = _seconds(end_line, pace, 2.0, 9.0) if end_line else 2.0
    ending = Ending(
        on_screen=_screen(end_line or first, max_words(end_seconds, pace)),
        seconds=end_seconds,
        visual=ENDING_VISUAL if end_line else None,
        presenter=end_line is not None,
        voice=end_line,
    )
    board = Storyboard(
        idea=text[:200].strip() if len(text) <= 200 else _screen(text, 30)[:200],
        inception="direct",
        pace=pace,
        hook=hook,
        scenes=scenes,
        ending=ending,
        narration=Narration(language=language),
    )
    total = hook.seconds + sum(s.seconds for s in scenes) + ending.seconds
    if total > MAX_SECONDS:
        raise ScriptTooLongError(f"{total:g} s; one video lasts at most {MAX_SECONDS} s")
    return board, max(MIN_SECONDS, math.ceil(total))
