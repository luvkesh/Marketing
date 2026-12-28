"""The draw, in code anyone can run again (Lucky Draw).

Inputs are public once the draw is done: the secret (``seed``, 64 hex characters, whose
SHA-256 was shown from the moment the giveaway opened) and the list of entries in order,
each named by the SHA-256 of the platform's comment id.

1. ``entries_hash`` = SHA-256 of the lines ``"<position>:<entry hash>"`` joined by ``\\n``.
2. Round ``r`` (1, 2, ...) picks from the entries not yet picked, in position order. For
   ``k`` = 0, 1, ...: ``h`` = SHA-256 of ``"<seed>:<entries_hash>:<r>:<k>"`` read as a
   256-bit number; the first ``h`` below the largest multiple of the count left gives the
   index ``h mod count`` (so no entry is likelier than another).

Nothing else goes in: not the time, not who pressed the button, not a model.
"""

import hashlib
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

SPACE = 2**256
MENTION = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]{1,30}")


def new_seed() -> str:
    return secrets.token_hex(32)


def seed_hash(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def entry_hash(platform_comment_id: str) -> str:
    return hashlib.sha256(platform_comment_id.encode()).hexdigest()


def entries_hash(hashes: Sequence[str]) -> str:
    lines = "\n".join(f"{i}:{h}" for i, h in enumerate(hashes, start=1))
    return hashlib.sha256(lines.encode()).hexdigest()


def pick_index(seed: str, digest: str, round_no: int, count: int) -> int:
    if count < 1:
        raise ValueError("nothing left to pick from")
    limit = (SPACE // count) * count
    k = 0
    while True:
        h = int(hashlib.sha256(f"{seed}:{digest}:{round_no}:{k}".encode()).hexdigest(), 16)
        if h < limit:
            return h % count
        k += 1


def pick(seed: str, digest: str, round_no: int, left: Sequence[int]) -> int:
    """The position picked in round ``round_no`` from the positions ``left`` (any order)."""
    ordered = sorted(left)
    return ordered[pick_index(seed, digest, round_no, len(ordered))]


@dataclass(frozen=True)
class Comment:
    platform_comment_id: str
    author_ref: str
    author_name: str
    text: str
    commented_at: datetime
    parent_ref: str | None


@dataclass(frozen=True)
class Rules:
    opens_at: datetime
    closes_at: datetime
    keyword: str | None
    min_mentions: int
    excluded: Sequence[str]
    own_account: str | None


def _handle(value: str) -> str:
    return value.strip().lstrip("@").casefold()


def qualifies(c: Comment, rules: Rules) -> bool:
    if c.parent_ref is not None:  # a reply to another comment is not an entry
        return False
    if not (rules.opens_at <= c.commented_at < rules.closes_at):
        return False
    left_out = {_handle(x) for x in rules.excluded}
    if _handle(c.author_ref) in left_out or _handle(c.author_name) in left_out:
        return False
    if rules.own_account is not None and c.author_ref == rules.own_account:
        return False
    if rules.keyword and rules.keyword.casefold() not in c.text.casefold():
        return False
    return len(MENTION.findall(c.text)) >= rules.min_mentions


def entries(comments: Sequence[Comment], rules: Rules) -> list[Comment]:
    """One entry per person: their first qualifying comment. In order of when they were
    written (then the platform's id), which is the order the draw reads."""
    ordered = sorted(comments, key=lambda c: (c.commented_at, c.platform_comment_id))
    seen: set[str] = set()
    out: list[Comment] = []
    for c in ordered:
        if c.author_ref in seen or not qualifies(c, rules):
            continue
        seen.add(c.author_ref)
        out.append(c)
    return out


def masked(name: str) -> str:
    """A name on the public record: the first two letters and the last, so entrants can find
    themselves without the list naming everyone."""
    text = name.strip().lstrip("@")
    if len(text) <= 3:
        return text[:1] + "**"
    return f"{text[:2]}{'*' * min(len(text) - 3, 6)}{text[-1]}"
