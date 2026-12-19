"""``voc@1``: customers' messages in a period counted by theme, in code (growth backlog G.8.1).

A message is a comment on one of the brand's posts or a WhatsApp message (``community_comment``,
spam left out) or a review (``review``), in one data realm. A theme matches a message when one
of its terms appears in the message as whole words, case and spacing ignored. Review flags
(``complaint``, ``urgent``) are counted as themes of their own. Shares are of every message in
the period; a period with no messages is unavailable, not zero. The change compares the same
theme in the period of equal length just before.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final
from uuid import UUID

METHOD: Final = "voc@1"
FLAG_THEMES: Final = {"complaint": "Complaints (review flags)", "urgent": "Urgent (review flags)"}
NO_MESSAGES: Final = "no customer messages in this period"
NONE_BEFORE: Final = "none in the period before"


@dataclass(frozen=True)
class Message:
    source: str  # "comment", "whatsapp" or "review"
    ref: UUID
    channel: str
    text: str
    at: datetime
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Theme:
    key: str  # a theme id, or "flag:<name>"
    name: str
    terms: tuple[str, ...]


@dataclass
class Count:
    theme: Theme
    count: int = 0
    previous: int = 0
    by_source: dict[str, int] = field(default_factory=dict)
    refs: list[UUID] = field(default_factory=list)


@dataclass(frozen=True)
class Result:
    total: int
    previous_total: int
    by_source: dict[str, int]
    counts: list[Count]


def normalize(term: str) -> str:
    return " ".join(term.casefold().split())


def _pattern(terms: Sequence[str]) -> re.Pattern[str] | None:
    words = [normalize(t) for t in terms if normalize(t)]
    if not words:
        return None
    alts = "|".join(r"\s+".join(map(re.escape, w.split(" "))) for w in words)
    return re.compile(rf"(?<!\w)(?:{alts})(?!\w)")


def matches(theme: Theme, message: Message) -> bool:
    if theme.key.startswith("flag:"):
        return theme.key.removeprefix("flag:") in message.flags
    pattern = _pattern(theme.terms)
    return pattern is not None and pattern.search(message.text.casefold()) is not None


def count(themes: Sequence[Theme], current: Sequence[Message], before: Sequence[Message]) -> Result:
    every = [*themes, *(Theme(f"flag:{k}", v, ()) for k, v in FLAG_THEMES.items())]
    counts = []
    for theme in every:
        c = Count(theme)
        for m in current:
            if matches(theme, m):
                c.count += 1
                c.by_source[m.source] = c.by_source.get(m.source, 0) + 1
                c.refs.append(m.ref)
        c.previous = sum(1 for m in before if matches(theme, m))
        counts.append(c)
    by_source: dict[str, int] = {}
    for m in current:
        by_source[m.source] = by_source.get(m.source, 0) + 1
    counts.sort(key=lambda c: (-c.count, c.theme.name.casefold()))
    return Result(len(current), len(before), by_source, counts)


def share(part: int, total: int) -> Decimal | None:
    """Percent of all messages, to one decimal; None (unavailable) without any message."""
    if total == 0:
        return None
    return (Decimal(part) * 100 / Decimal(total)).quantize(Decimal("0.1"), ROUND_HALF_EVEN)


def change(now: int, before: int) -> Decimal | None:
    """Percent change against the period before; None (unavailable) when it had none."""
    if before == 0:
        return None
    return (Decimal(now - before) * 100 / Decimal(before)).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
