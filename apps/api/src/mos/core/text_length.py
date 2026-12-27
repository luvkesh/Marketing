"""Text length as platforms count it (backlog 4.2.1): plain code points after NFC, X's
weighted count, and YouTube's tag total. Pure functions, used by the format limits
(``mos.creative.formats``) and the agents' guards (``mos.agents.validation``)."""

import re
import unicodedata
from collections.abc import Sequence
from typing import Final, Literal

Counting = Literal["characters", "x_weighted", "youtube_tags"]

_URL: Final = re.compile(
    r"(?i)\b(?:https?://\S+|www\.\S+|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:/\S*)?)"
)
# Python's \w leaves out vowel signs and other marks (Mn, Mc), so ``#दिवाली`` would match only
# ``#द``. The patterns find where a tag starts; ``_word_end`` then takes the whole word,
# marks and the joiners Indic scripts use included.
_HASHTAG_START: Final = re.compile(r"[#\uff03](?=\w)")  # also the fullwidth sign
_MENTION_START: Final = re.compile(r"@(?=\w)")
_JOINERS: Final = frozenset("\u200c\u200d")
# twitter-text v3: these code point ranges weigh 1, everything else 2.
_LIGHT: Final = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
X_URL_LENGTH: Final = 23


def _light(code: int) -> bool:
    return any(a <= code <= b for a, b in _LIGHT)


def _x_weigh(text: str) -> int:
    total = 0
    i, n = 0, len(text)
    while i < n:
        code = ord(text[i])
        if 0x1F1E6 <= code <= 0x1F1FF and i + 1 < n and 0x1F1E6 <= ord(text[i + 1]) <= 0x1F1FF:
            total += 2  # a flag: two regional indicators
            i += 2
            continue
        weight = 1 if _light(code) else 2
        j = i + 1
        while j < n:
            nxt = ord(text[j])
            if nxt in (0xFE0E, 0xFE0F, 0x20E3):
                if nxt != 0xFE0E:
                    weight = 2  # emoji presentation or a keycap
                j += 1
            elif weight == 2 and (0x1F3FB <= nxt <= 0x1F3FF or 0xE0020 <= nxt <= 0xE007F):
                j += 1  # skin tone or tag characters of the same emoji
            elif weight == 2 and nxt == 0x200D and j + 1 < n:
                j += 2  # joined to the next emoji
            else:
                break
        total += weight
        i = j
    return total


def x_length(text: str) -> int:
    """X's weighted length: NFC, links count 23, emoji 2, CJK and most other scripts 2."""
    text = unicodedata.normalize("NFC", text)
    total, start = 0, 0
    for match in _URL.finditer(text):
        total += _x_weigh(text[start : match.start()]) + X_URL_LENGTH
        start = match.end()
    return total + _x_weigh(text[start:])


def youtube_tags_length(tags: Sequence[str]) -> int:
    """YouTube counts each separator, and 2 quotes around a tag with a space."""
    kept = [t for t in tags if t.strip()]
    return sum(len(t) + (2 if " " in t else 0) for t in kept) + max(len(kept) - 1, 0)


def length(value: str | Sequence[str], counting: Counting) -> int:
    if counting == "youtube_tags":
        items = [value] if isinstance(value, str) else list(value)
        return youtube_tags_length([unicodedata.normalize("NFC", t) for t in items])
    assert isinstance(value, str)  # noqa: S101 (only tags are lists)
    if counting == "x_weighted":
        return x_length(value)
    return len(unicodedata.normalize("NFC", value))


def _in_word(char: str, extra: str = "") -> bool:
    return (
        char.isalnum()
        or char == "_"
        or char in extra
        or char in _JOINERS
        or unicodedata.category(char)[0] == "M"
    )


def _tags(text: str, start: re.Pattern[str], before: str, inside: str) -> list[str]:
    found: list[str] = []
    end = 0
    for match in start.finditer(text):
        i = match.start()
        if i < end:
            continue
        if i > 0 and (_in_word(text[i - 1]) or text[i - 1] in before):
            continue
        end = match.end()
        while end < len(text) and _in_word(text[end], inside):
            end += 1
        found.append(text[i:end])
    return found


def hashtag_words(text: str) -> list[str]:
    """Each hashtag in full, the sign included (``#दिवाली``, ``#عرض_خاص``)."""
    return _tags(text, _HASHTAG_START, "&#\uff03", "")


def mention_words(text: str) -> list[str]:
    """Each @mention in full, the sign included."""
    return _tags(text, _MENTION_START, ".@", ".")


def hashtags(text: str) -> int:
    return len(hashtag_words(text))


def mentions(text: str) -> int:
    return len(mention_words(text))
