"""Clip Mine's moments (owner 2026-12-28): from a long video's words, with their times, the
short clips worth posting, each with its opening line and its captions.

Everything here is code over the transcript; nothing reads a file or calls a model.

- ``words_from_transcribe`` reads Amazon Transcribe's batch output (``results.items``: a
  ``pronunciation`` item has ``start_time``, ``end_time`` and ``alternatives[0].content``;
  a ``punctuation`` item has no times and belongs to the word before it).
- ``sentences`` groups the words into sentences: at ``.``, ``?``, ``!`` or ``।``, at a
  pause of ``PAUSE_SPLIT`` seconds, and never longer than ``LONGEST_SENTENCE`` seconds (a
  long one is split at its longest pause).
- A clip always starts at a sentence's first word and ends at a sentence's last word, so
  nobody is cut off mid-word. Its length keeps to the band the person chose
  (``LENGTHS``).
- ``rules_pick`` is the picker without the AI: every run of whole sentences that fits the
  band is scored by how it opens (a question, a number, "you", a strong word), how lively
  it is (words a second) and whether it stands on its own (it does not open with "and",
  "so", "um" or "this"), and the best that do not overlap are kept. ``check_picks`` holds
  the AI's picks (``d4.clip_finder``) to the same rules, so a pick that breaks one is
  dropped, never cut.
- ``opening_line`` is the words on screen in the first seconds when the AI did not write
  one: the clip's first sentence, shortened at a word to ``MAX_HOOK_WORDS``.
- ``captions`` splits a clip's words into short groups shown one after another, the word
  being said picked out.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

Length = Literal["short", "medium", "long"]
# Seconds a clip may last (Reels stop at 90 s, Shorts at 180 s).
LENGTHS: Final[dict[str, tuple[float, float]]] = {
    "short": (15.0, 35.0),
    "medium": (30.0, 60.0),
    "long": (55.0, 90.0),
}
MAX_CLIPS: Final = 15
DEFAULT_CLIPS: Final = 10
PAUSE_SPLIT: Final = 1.2
LONGEST_SENTENCE: Final = 20.0
MAX_HOOK_WORDS: Final = 9
MAX_HOOK_CHARS: Final = 80
# Captions: a few words at a time, never across a sentence or a long pause.
CAPTION_WORDS: Final = 3
CAPTION_CHARS: Final = 22
CAPTION_GAP: Final = 0.6
# Clips may touch, never overlap; two picks share at most this much.
MAX_OVERLAP: Final = 0.0
_ENDS: Final = re.compile(r"[.?!\u0964\u0965]['\")\]]*$")
_WORD: Final = re.compile(r"[\w\u0900-\u097f']+", re.UNICODE)
_WEAK_START: Final = frozenset(
    {
        "and", "but", "so", "um", "uh", "er", "like", "also", "then", "because", "or",
        "this", "that", "these", "those", "it", "he", "she", "they", "which", "yeah", "okay",
        "ok", "right", "anyway", "aur", "toh", "lekin", "matlab",
    }
)  # fmt: skip
_STRONG: Final = frozenset(
    {
        "why", "how", "what", "secret", "mistake", "mistakes", "never", "always", "stop",
        "best", "worst", "truth", "biggest", "nobody", "everyone", "most", "first", "only",
        "free", "save", "wrong", "simple", "easy", "fast", "real", "problem", "money",
        "kyun", "kaise", "kya", "galti", "sach", "sabse",
    }
)  # fmt: skip
_YOU: Final = frozenset({"you", "your", "you're", "aap", "aapka", "aapki", "tum"})


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class Sentence:
    index: int
    start: float
    end: float
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Moment:
    """A clip: whole sentences ``first`` to ``last`` (indices), its times, its opening line
    and why it was picked."""

    first: int
    last: int
    start: float
    end: float
    hook: str
    title: str
    why: str
    score: int

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class Caption:
    start: float
    end: float
    words: tuple[Word, ...]


def _seconds(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def words_from_transcribe(document: Any) -> list[Word]:
    """The spoken words of a Transcribe batch result, punctuation joined to the word before."""
    if not isinstance(document, dict):
        return []
    results = document.get("results")
    items = results.get("items") if isinstance(results, dict) else None
    words: list[Word] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        alternatives = item.get("alternatives")
        if not isinstance(alternatives, list) or not alternatives:
            continue
        first = alternatives[0]
        content = str(first.get("content") or "").strip() if isinstance(first, dict) else ""
        if not content:
            continue
        if item.get("type") == "punctuation":
            if words:
                last = words[-1]
                words[-1] = Word(last.text + content, last.start, last.end)
            continue
        start, end = _seconds(item.get("start_time")), _seconds(item.get("end_time"))
        if start is None or end is None or end < start:
            continue
        if words and start < words[-1].start:
            continue
        words.append(Word(content, start, end))
    return words


def compact(words: Iterable[Word]) -> list[list[Any]]:
    """Words as ``[text, start ms, end ms]``, the shape kept with the source."""
    return [[w.text, round(w.start * 1000), round(w.end * 1000)] for w in words]


def expand(rows: Any) -> list[Word]:
    out: list[Word] = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, list) and len(row) == 3:
            out.append(Word(str(row[0]), int(row[1]) / 1000, int(row[2]) / 1000))
    return out


def _split_long(words: list[Word]) -> list[list[Word]]:
    if len(words) < 2 or words[-1].end - words[0].start <= LONGEST_SENTENCE:
        return [words]
    gaps = [(words[i + 1].start - words[i].end, i) for i in range(len(words) - 1)]
    # The longest pause, the comma first when pauses tie.
    _, at = max(gaps, key=lambda g: (g[0] + (0.05 if words[g[1]].text.endswith(",") else 0), -g[1]))
    return _split_long(words[: at + 1]) + _split_long(words[at + 1 :])


def sentences(words: Sequence[Word]) -> list[Sentence]:
    groups: list[list[Word]] = []
    current: list[Word] = []
    for i, word in enumerate(words):
        if current and word.start - current[-1].end >= PAUSE_SPLIT:
            groups.append(current)
            current = []
        current.append(word)
        if _ENDS.search(word.text) or i == len(words) - 1:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    out: list[Sentence] = []
    for group in groups:
        for part in _split_long(group):
            if part:
                out.append(Sentence(len(out), part[0].start, part[-1].end, tuple(part)))
    return out


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _WORD.findall(text)]


def _opening_score(first: Sentence) -> float:
    tokens = _tokens(first.text)
    if not tokens:
        return 0.0
    score = 0.0
    if first.text.rstrip("'\")]").endswith("?"):
        score += 3.0
    if any(ch.isdigit() for ch in first.text):
        score += 2.0
    if _STRONG.intersection(tokens[:8]):
        score += 2.0
    if _YOU.intersection(tokens):
        score += 1.5
    if tokens[0] in _WEAK_START:
        score -= 4.0
    if len(tokens) <= 14:
        score += 1.0
    return score


def _body_score(span: Sequence[Sentence]) -> float:
    words = sum(len(s.words) for s in span)
    seconds = max(0.1, span[-1].end - span[0].start)
    rate = words / seconds
    # Lively speech is about 2.3 to 3.3 words a second; long silences score low.
    lively = 2.0 - abs(rate - 2.8)
    tokens = [t for s in span for t in _tokens(s.text)]
    strong = len(_STRONG.intersection(tokens))
    questions = sum(1 for s in span if s.text.rstrip("'\")]").endswith("?"))
    return lively + 0.4 * min(strong, 5) + 0.5 * min(questions, 3)


def spans(all_sentences: Sequence[Sentence], length: str) -> Iterable[tuple[int, int]]:
    """Every run of whole sentences (first, last) whose length is in the band."""
    low, high = LENGTHS[length]
    for i, first in enumerate(all_sentences):
        for j in range(i, len(all_sentences)):
            seconds = all_sentences[j].end - first.start
            if seconds > high:
                break
            if seconds >= low:
                yield i, j


# Small words a cut opening line should not end on ("lose money in the...").
_TRAILING: Final = frozenset(
    {
        "a", "an", "the", "in", "of", "to", "and", "or", "for", "on", "at", "with", "is",
        "are", "was", "by", "from", "as", "that", "this", "our", "your", "my",
    }
)  # fmt: skip


def opening_line(first: Sentence) -> str:
    """The clip's first sentence as its opening line; a long one is cut at a comma when
    one comes late enough, else before the small words at its end."""
    words = first.text.split()
    if len(words) <= MAX_HOOK_WORDS:
        return " ".join(words)[:MAX_HOOK_CHARS]
    words = words[:MAX_HOOK_WORDS]
    commas = [k for k, w in enumerate(words) if w.endswith((",", ";", ":")) and k >= 3]
    if commas:
        words = words[: commas[-1] + 1]
    else:
        while len(words) > 4 and words[-1].lower().strip(",;:-") in _TRAILING:
            words.pop()
    return (" ".join(words).rstrip(",;:-") + "\u2026")[:MAX_HOOK_CHARS]


def _same_line(hook: str) -> str:
    return " ".join(_tokens(hook))


def _title(span: Sequence[Sentence]) -> str:
    text = " ".join(s.text for s in span)
    return text[:97].rsplit(" ", 1)[0] + "\u2026" if len(text) > 100 else text


def overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return min(a[1], b[1]) - max(a[0], b[0]) > MAX_OVERLAP


def rules_pick(all_sentences: Sequence[Sentence], length: str, count: int) -> list[Moment]:
    """The best non-overlapping clips by the scores above, best first."""
    scored: list[tuple[float, int, int]] = []
    for i, j in spans(all_sentences, length):
        span = all_sentences[i : j + 1]
        score = 2.0 * _opening_score(span[0]) + _body_score(span)
        if _tokens(span[-1].text)[-1:] and not _ENDS.search(span[-1].words[-1].text):
            score -= 0.5
        scored.append((score, i, j))
    scored.sort(key=lambda s: (-s[0], s[1], s[2]))
    kept: list[Moment] = []
    if not scored:
        return kept
    best, worst = scored[0][0], scored[-1][0]
    for score, i, j in scored:
        times = (all_sentences[i].start, all_sentences[j].end)
        if any(overlaps(times, (m.start, m.end)) for m in kept):
            continue
        span = all_sentences[i : j + 1]
        # A talk that says the same line twice gives one clip of it, not two alike.
        if any(_same_line(m.hook) == _same_line(opening_line(span[0])) for m in kept):
            continue
        share = 1.0 if best == worst else (score - worst) / (best - worst)
        kept.append(
            Moment(
                first=i,
                last=j,
                start=times[0],
                end=times[1],
                hook=opening_line(span[0]),
                title=_title(span),
                why="Picked by its opening and how lively it is (no AI).",
                score=max(1, min(100, round(40 + 59 * share))),
            )
        )
        if len(kept) >= count:
            break
    return kept


@dataclass(frozen=True)
class Pick:
    """One of the AI's picks as it answered (sentence indices and its words)."""

    first: int
    last: int
    hook: str
    title: str
    why: str
    score: int


@dataclass(frozen=True)
class Dropped:
    index: int
    reason: str


def hook_problem(hook: str) -> str | None:
    words = hook.split()
    if not words:
        return "hook_empty"
    if len(words) > MAX_HOOK_WORDS + 3 or len(hook) > MAX_HOOK_CHARS:
        return "hook_too_long"
    return None


def check_picks(
    all_sentences: Sequence[Sentence], length: str, count: int, picks: Sequence[Pick]
) -> tuple[list[Moment], list[Dropped]]:
    """The picks that keep the rules, in the order given, and why the others were left out:
    sentences that do not exist, a length outside the band, an overlap with a pick kept
    before it, an opening line too long, or more picks than asked for."""
    low, high = LENGTHS[length]
    kept: list[Moment] = []
    dropped: list[Dropped] = []
    for n, pick in enumerate(picks):
        if not 0 <= pick.first <= pick.last < len(all_sentences):
            dropped.append(Dropped(n, "no_such_sentence"))
            continue
        start, end = all_sentences[pick.first].start, all_sentences[pick.last].end
        if not low - 0.5 <= end - start <= high + 0.5:
            dropped.append(Dropped(n, "length_off"))
            continue
        if any(overlaps((start, end), (m.start, m.end)) for m in kept):
            dropped.append(Dropped(n, "overlaps"))
            continue
        hook = " ".join(pick.hook.split())
        problem = hook_problem(hook)
        if problem is not None:
            dropped.append(Dropped(n, problem))
            continue
        if any(_same_line(m.hook) == _same_line(hook) for m in kept):
            dropped.append(Dropped(n, "same_hook"))
            continue
        if len(kept) >= count:
            dropped.append(Dropped(n, "too_many"))
            continue
        kept.append(
            Moment(
                first=pick.first,
                last=pick.last,
                start=start,
                end=end,
                hook=hook,
                title=" ".join(pick.title.split())[:200] or _title(
                    all_sentences[pick.first : pick.last + 1]),
                why=" ".join(pick.why.split())[:400],
                score=max(1, min(100, pick.score)),
            )
        )  # fmt: skip
    return kept, dropped


def words_between(words: Sequence[Word], start: float, end: float) -> list[Word]:
    """The words said from ``start`` to ``end`` (a word counts when its middle is inside)."""
    return [w for w in words if start - 1e-6 <= (w.start + w.end) / 2 <= end + 1e-6]


def captions(words: Sequence[Word], start: float) -> list[Caption]:
    """Caption groups for a clip that starts at ``start`` (times from the clip's start): at
    most ``CAPTION_WORDS`` words and ``CAPTION_CHARS`` characters, a new group after a
    sentence's end or a pause. A group stays until the next one starts (or a pause)."""
    groups: list[list[Word]] = []
    for word in words:
        shifted = Word(word.text, max(0.0, word.start - start), max(0.0, word.end - start))
        current = groups[-1] if groups else None
        if (
            current is None
            or len(current) >= CAPTION_WORDS
            or len(" ".join(w.text for w in current)) + 1 + len(word.text) > CAPTION_CHARS
            or _ENDS.search(current[-1].text)
            or shifted.start - current[-1].end >= CAPTION_GAP
        ):
            groups.append([shifted])
        else:
            current.append(shifted)
    out: list[Caption] = []
    for k, group in enumerate(groups):
        end = group[-1].end
        if k + 1 < len(groups):
            nxt = groups[k + 1][0].start
            end = nxt if nxt - end < CAPTION_GAP else end + 0.2
        out.append(Caption(group[0].start, max(end, group[0].start + 0.2), tuple(group)))
    return out


def minutes(duration_ms: int) -> int:
    """Started minutes of a source (what finding its clips costs)."""
    return max(1, -(-duration_ms // 60_000))
