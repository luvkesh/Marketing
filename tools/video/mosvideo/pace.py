"""When each word of a line is said, heard from the take itself.

An acted scene moves on a word ("the arrow lands on *goal*"). Counting letters put that up to
two seconds early or late, because a voice rests between sentences and reads some words slowly.
The rests can be heard, so the line's sentences are laid on the stretches of speech between
them, and only inside a sentence do letters decide.
"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Any

import numpy as np

HOP = 0.01  # seconds
QUIET = 0.03  # of the take's loudest moment
REST = 0.09  # a silence shorter than this is part of a word (the closed lips of a "p")
# A sentence ends at one of these; a comma, a colon or a dash may have a rest and may not. The
# full stops inside "A.E.D. for Dubai" and after the initial in "David Z. Morris" are none; the
# one after "AutoGrow X" is.
STOP = re.compile(r"(?<!\b[A-Z]\.[A-Z])[.!?।…]+[\"”’)]*\s+")
INITIAL = re.compile(r"\b[A-Z][a-z]+ [A-WYZ]$")

At = list[tuple[int, float]]  # where a word starts in the text, and when it is said


def rests(x: np.ndarray[Any, Any], rate: int) -> list[tuple[float, float]]:
    """The silences inside a take: when each starts and ends."""
    hop = int(HOP * rate)
    n = len(x) // hop
    if not n:
        return []
    loud = np.sqrt((x[: n * hop].reshape(n, hop).astype(np.float64) ** 2).mean(axis=1))
    quiet = np.concatenate([[False], loud < QUIET * loud.max(), [False]])
    edges = np.flatnonzero(np.diff(quiet.astype(int)))
    found = [(a * HOP, b * HOP) for a, b in zip(edges[::2], edges[1::2], strict=True)]
    return [(a, b) for a, b in found if b - a >= REST and a > 0.05 and b < (n - 5) * HOP]


def weight(text: str) -> float:
    """About how long a piece of text takes to say, in letters."""
    out = 0.0
    for word in re.findall(r"\S+", text):
        bare = re.sub(r"[^\w₹$%]", "", word)
        spelled = len(bare) > 1 and bare.isupper() and bare.isascii() and bare.isalpha()
        # A figure is longer said than written, and so are capitals that are spelled out.
        out += sum(3.0 if c.isdigit() or c in "₹$%" else 2.5 if spelled else 1.0 for c in bare) + 0.8
        out += 1.5 if word[-1] in ",–:;" else 0.0
    return out


def _cuts(text: str) -> list[tuple[int, int]]:
    """Where each sentence of the text starts and ends."""
    ends = [m.end() for m in STOP.finditer(text) if not INITIAL.search(text[: m.start()])]
    return [(a, b) for a, b in pairwise([0, *ends, len(text)]) if text[a:b].strip()]


def sentences(text: str) -> list[str]:
    return [text[a:b].strip() for a, b in _cuts(text)]


def _voiced(a: float, b: float, gaps: list[tuple[float, float]]) -> float:
    return b - a - sum(max(0.0, min(b, h) - max(a, g)) for g, h in gaps)


def parts(text: str, x: np.ndarray[Any, Any], rate: int) -> list[tuple[str, float, float]] | None:
    """Each sentence of `text`, and when it is said in the take `x`; None when the take's rests
    do not tell where the sentences end."""
    found = _laid(text, rests(x, rate), len(x) / rate)
    return None if found is None else [(text[a:b], start, stop) for a, b, start, stop in found]


def _laid(
    text: str, gaps: list[tuple[float, float]], total: float
) -> list[tuple[int, int, float, float]] | None:
    """The text's sentences on the stretches of speech: where each starts and ends in the text,
    and when it is said. None when there are too few rests, or when the only ones there are
    stand inside a word: a sentence would then be said in no time, or take far too long (27 Dec
    2026: a pause was put into "app-roves", and that line's cards came three seconds late)."""
    spans = _cuts(text)

    def voiced(a: float, b: float) -> float:
        return _voiced(a, b, gaps)

    weights = [weight(text[a:b]) for a, b in spans]
    pace = voiced(0.0, total) / max(1.0, sum(weights))
    # Which rest stands after each sentence but the last: the choice whose sentences are all said
    # at about the same pace, longer rests first. best[j]: the cheapest way to put the sentences
    # so far with the last of them ending at rest j.
    ends = [(0.0, 0.0), *gaps, (total, total)]
    last = len(ends) - 1
    best: dict[int, tuple[float, list[int]]] = {0: (0.0, [])}
    for i, w in enumerate(weights):
        final = i == len(weights) - 1
        now: dict[int, tuple[float, list[int]]] = {}
        for j in [last] if final else range(1, last):
            for k, (cost, path) in best.items():
                if k >= j:
                    continue
                off = voiced(ends[k][1], ends[j][0]) - pace * w
                here = cost + off * off / (pace * w + 0.15) - 1.2 * min(0.6, ends[j][1] - ends[j][0])
                if j not in now or here < now[j][0]:
                    now[j] = (here, [*path, j])
        if not now:
            return None
        best = now
    path = [0, *min(best.values())[1]]
    for w, (j, k) in zip(weights, pairwise(path), strict=True):
        said, want = voiced(ends[j][1], ends[k][0]), pace * w
        if not 0.45 * want - 0.1 <= said <= 1.8 * want + 0.3:
            return None
    return [(a, b, ends[j][1], ends[k][0]) for (a, b), (j, k) in zip(spans, pairwise(path), strict=True)]


def said_at(text: str, x: np.ndarray[Any, Any], rate: int) -> At:
    """When each word of `text` starts in its take `x`."""
    total = len(x) / rate
    gaps = rests(x, rate)
    out: At = []
    # With fewer rests than sentences, letters decide for the whole line.
    for a, b, start, stop in _laid(text, gaps, total) or [(0, len(text), 0.0, total)]:
        w = weight(text[a:b])
        speech = _voiced(start, stop, gaps)
        for m in re.finditer(r"\S+", text[a:b]):
            want = speech * (weight(text[a : a + m.start()]) / max(1.0, w))
            t = start + want
            for g, h in gaps:  # a rest inside the sentence is not speech
                if start < g < t + 1e-6 and h <= stop + 1e-6:
                    t += h - g
            out.append((a + m.start(), round(float(min(t, total)), 3)))
    return out
