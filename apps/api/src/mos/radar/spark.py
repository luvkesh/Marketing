"""Spark Radar's sums, all in code (CLAUDE.md constraints 3, 5 and 6).

``spark-lift@1``: a video's views over the median views of the same account's other videos
that have views and are at least a day old. It needs the video's own views, at least
``MIN_OTHERS`` such other videos and a median above zero; otherwise it is unavailable, with
the reason. A video at ``STANDOUT_LIFT`` or more is a standout.

``spark-why@1``: what was different about a standout, compared with the same account's
other videos. A trait is named only when the standout has it and fewer than half of the
others do, with the count, so the person sees how unusual it was. It says what was
different, not that it caused the views.

``spark-pattern@1``: an opening line made reusable: numbers and amounts become a blank to
fill in.
"""

import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

LIFT_RULE: Final = "spark-lift@1"
WHY_RULE: Final = "spark-why@1"
PATTERN_RULE: Final = "spark-pattern@1"
MIN_OTHERS: Final = 5
STANDOUT_LIFT: Final = Decimal(3)
SETTLE: Final = timedelta(days=1)
MAX_OPENING: Final = 160

NO_VIEWS: Final = "The platform did not share this video's views."
TOO_NEW: Final = "Posted less than a day ago: its views are still coming in."
TOO_FEW: Final = (
    f"Fewer than {MIN_OTHERS} of the account's other videos have views to compare with."
)
ZERO_BASE: Final = "The account's other videos have no views yet."


@dataclass(frozen=True)
class Seen:
    """What the sums need from one video."""

    key: str
    opening: str
    kind: str
    seconds: int | None
    posted_at: datetime
    views: int | None
    comments: int | None


def opening_line(caption: str) -> str:
    """The first line of a caption or title, without hashtags, at most ``MAX_OPENING``."""
    for line in caption.splitlines():
        words = [w for w in line.split() if not w.startswith("#")]
        if words:
            text = " ".join(words)
            return text if len(text) <= MAX_OPENING else text[: MAX_OPENING - 1].rstrip() + "…"
    return ""


def lift(
    video: Seen, others: list[Seen], now: datetime
) -> tuple[Decimal | None, int | None, str | None]:
    """(lift to two decimals, the median it was compared with, reason when unavailable)."""
    if video.views is None:
        return None, None, NO_VIEWS
    if now - video.posted_at < SETTLE:
        return None, None, TOO_NEW
    counted = [o.views for o in others if o.views is not None and now - o.posted_at >= SETTLE]
    if len(counted) < MIN_OTHERS:
        return None, None, TOO_FEW
    base = int(statistics.median(counted))
    if base <= 0:
        return None, base, ZERO_BASE
    value = (Decimal(video.views) / Decimal(base)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return value, base, None


_NUMBER: Final = re.compile(r"(?:₹|rs\.?\s?|\$|£|€)?\d[\d,.]*(?:k|m|%)?", re.IGNORECASE)
_PERSONAL: Final = re.compile(r"^(?:i|i'm|i've|i'd|my|me)\b", re.IGNORECASE)
_PUSH: Final = re.compile(
    r"\b(?:stop|never|don't|nobody|no one|mistakes?|wrong|myth|truth|secret)\b", re.IGNORECASE
)
_HOW: Final = re.compile(r"\bhow (?:to|i|we|you)\b", re.IGNORECASE)

# (trait, what it says) for the opening line.
OPENING_TRAITS: Final = (
    ("question", "opens with a question"),
    ("number", "puts a number in the opening line"),
    ("personal", "opens with a first-person story"),
    ("push", "opens by pushing against a habit or belief"),
    ("how", "promises to show how"),
    ("short", "opens in eight words or fewer"),
)


def traits_of(opening: str) -> set[str]:
    words = opening.split()
    found = set()
    if "?" in opening:
        found.add("question")
    if _NUMBER.search(opening):
        found.add("number")
    if _PERSONAL.search(opening):
        found.add("personal")
    if _PUSH.search(opening):
        found.add("push")
    if _HOW.search(opening):
        found.add("how")
    if 0 < len(words) <= 8:
        found.add("short")
    return found


def _rare(have: int, total: int) -> bool:
    return total > 0 and have * 2 < total


def why(video: Seen, others: list[Seen]) -> list[dict[str, str]]:
    """What was different about ``video`` next to ``others``, each with its count."""
    total = len(others)
    if total == 0:
        return []
    out: list[dict[str, str]] = []
    mine = traits_of(video.opening)
    theirs = [traits_of(o.opening) for o in others]
    for trait, says in OPENING_TRAITS:
        have = sum(trait in t for t in theirs)
        if trait in mine and _rare(have, total):
            out.append(
                {"trait": trait, "text": f"It {says}; {have} of its {total} other videos do."}
            )
    lengths = [o.seconds for o in others if o.seconds]
    if video.seconds and len(lengths) >= MIN_OTHERS:
        usual = statistics.median(lengths)
        if video.seconds <= usual * 0.7:
            out.append(
                {
                    "trait": "shorter",
                    "text": f"It runs {video.seconds} s, shorter than its usual {round(usual)} s.",
                }
            )
        elif video.seconds >= usual * 1.3:
            out.append(
                {
                    "trait": "longer",
                    "text": f"It runs {video.seconds} s, longer than its usual {round(usual)} s.",
                }
            )
    kinds = [o.kind for o in others]
    if _rare(kinds.count(video.kind), total):
        out.append(
            {
                "trait": "format",
                "text": f"It is a {video.kind}; {kinds.count(video.kind)} of its {total} other"
                " videos are.",
            }
        )
    rates = [
        o.comments / o.views for o in others if o.views and o.comments is not None and o.views > 0
    ]
    if video.views and video.comments is not None and len(rates) >= MIN_OTHERS:
        usual_rate = statistics.median(rates)
        if usual_rate > 0 and video.comments / video.views >= usual_rate * 2:
            out.append(
                {
                    "trait": "talk",
                    "text": "It got people talking: more than twice the usual comments for"
                    " each view.",
                }
            )
    return out


def pattern(opening: str) -> str:
    """The opening line with its numbers and amounts as a blank: "3 mistakes I made" →
    "[number] mistakes I made"."""
    return _NUMBER.sub("[number]", opening).strip()
