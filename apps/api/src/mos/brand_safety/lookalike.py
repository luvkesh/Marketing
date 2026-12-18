"""Accounts that look like the brand's own (backlog H.7.3, rule ``lookalike@1``), in code.

A handle or display name is compared with the brand's own handles and names after folding
case, dropping separators and mapping look-alike characters (``0`` for ``o``, Cyrillic
U+0430 for ``a``, ``rn`` for ``m``). It looks like the brand when, in this order:

- ``same_name``: it is one of the brand's names, written exactly, by an account that is not
  the brand's;
- ``swapped_characters``: it only differs by look-alike characters;
- ``extra_words``: it is the brand's name or handle plus words such as "official",
  "support" or "care";
- ``near_spelling``: one edit away (a letter added, dropped, changed or two swapped) from a
  name of 5 or more characters, two from one of 10 or more.

The brand's own handles never alert. Short names (under 4 characters) are not compared.
"""

import unicodedata
from dataclasses import dataclass
from functools import cache
from typing import Final

RULE: Final = "lookalike@1"
MIN_LENGTH: Final = 4

# Words impersonators add to a brand's name (kept as data, lowercase).
FILLER: Final = frozenset(
    {
        "official",
        "officials",
        "real",
        "the",
        "my",
        "team",
        "hq",
        "india",
        "in",
        "ind",
        "support",
        "supports",
        "care",
        "customer",
        "customers",
        "service",
        "services",
        "help",
        "helpline",
        "helpdesk",
        "desk",
        "contact",
        "info",
        "refund",
        "refunds",
        "booking",
        "bookings",
        "offers",
        "offer",
        "deals",
        "app",
        "admin",
        "verified",
    }
)
# Look-alike characters folded to the letter they pass for.
_CONFUSABLE: Final = {
    "0": "o",
    "1": "l",
    "i": "l",
    "!": "l",
    "|": "l",
    "3": "e",
    "4": "a",
    "@": "a",
    "5": "s",
    "$": "s",
    "7": "t",
    "8": "b",
    # Cyrillic and Armenian letters that look Latin.
    "\u0430": "a",
    "\u0435": "e",
    "\u043e": "o",
    "\u0440": "p",
    "\u0441": "c",
    "\u0445": "x",
    "\u0443": "y",
    "\u0456": "l",
    "\u0458": "j",
    "\u0455": "s",
    "\u0501": "d",
    "\u0578": "n",
}
_SEQUENCES: Final = (("rn", "m"), ("vv", "w"), ("cl", "d"))


@dataclass(frozen=True)
class Match:
    reason: str
    looks_like: str


def key(text: str) -> str:
    """Case folded letters and digits only: ``@Sky_Ways`` → ``skyways``."""
    folded = unicodedata.normalize("NFKC", text).casefold().lstrip("@")
    return "".join(c for c in folded if c.isalnum())


def _defang(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold().lstrip("@")
    mapped = "".join(_CONFUSABLE.get(c, c) for c in folded)
    letters = "".join(c for c in mapped if c.isalnum())
    for seq, letter in _SEQUENCES:
        letters = letters.replace(seq, letter)
    return letters


def _only_filler(rest: str) -> bool:
    """Whether ``rest`` is nothing but filler words run together."""

    @cache
    def split(i: int) -> bool:
        if i == len(rest):
            return True
        return any(
            rest.startswith(word, i) and split(i + len(word))
            for word in FILLER
            if len(word) <= len(rest) - i
        )

    return bool(rest) and split(0)


def _extra_words(candidate: str, target: str) -> bool:
    start = candidate.find(target)
    if start < 0 or candidate == target:
        return False
    before, after = candidate[:start], candidate[start + len(target) :]
    return all(not part or _only_filler(part) for part in (before, after))


def distance(a: str, b: str) -> int:
    """Edit distance with swapped neighbours as one edit (optimal string alignment)."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(rows[-1][j] + 1, row[j - 1] + 1, rows[-1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], rows[-2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]


def own_keys(own_handles: list[str], platform: str) -> set[str]:
    """The brand's own handles on ``platform`` (``"x:skyways"``) or on every platform."""
    found: set[str] = set()
    for entry in own_handles:
        where, sep, handle = entry.partition(":")
        if not sep:
            found.add(key(entry))
        elif where.casefold() == platform.casefold():
            found.add(key(handle))
    return found


def match(handle: str, platform: str, own_handles: list[str], names: list[str]) -> Match | None:
    """Why ``handle`` (a handle or display name on ``platform``) looks like the brand, or
    ``None``."""
    candidate = key(handle)
    if not candidate or candidate in own_keys(own_handles, platform):
        return None
    targets: list[tuple[str, str]] = []  # (key, as the brand wrote it)
    for written in [*names, *(h.partition(":")[2] or h for h in own_handles)]:
        k = key(written)
        if len(k) >= MIN_LENGTH and k not in (t for t, _ in targets):
            targets.append((k, written))
    defanged = _defang(handle)
    for target, written in targets:
        if candidate == target:
            return Match("same_name", written)
    for target, written in targets:
        if defanged == _defang(target):
            return Match("swapped_characters", written)
    for target, written in targets:
        if _extra_words(candidate, target) or _extra_words(defanged, _defang(target)):
            return Match("extra_words", written)
    for target, written in targets:
        allowed = 2 if len(target) >= 10 else 1 if len(target) >= 5 else 0
        close = allowed and abs(len(candidate) - len(target)) <= allowed
        if close and distance(candidate, target) <= allowed:
            return Match("near_spelling", written)
    return None
