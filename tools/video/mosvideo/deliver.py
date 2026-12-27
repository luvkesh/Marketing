"""How a line is delivered: a real rest after every sentence, and a voice that means what it says.

Owner, 2026-12-27: "there are not enough gaps even between 2 sentences. No pauses. Please
rectify this throughout the videos", and of "They will!": "should be exciting but it sounds
very dull ... ensure that the voice pitch and modulation is checked properly".

Measured in the films of that day: one sentence end in eight had no rest at all and the others
0.3 s; a line said in one breath sinks, so its later sentences come out low and flat; and the
voice model has no notion of excitement ("They will!" moved 5 semitones, the flattest sentence
of its film). So here:

- every sentence is a take of its own (or, for a voice that reads feeling from the sentences
  around it, is cut out of the line's take), and the rests between them are set, not hoped for;
- a sentence that comes out flatter than its kind may be has its melody widened, and one that
  ends in "!" is lifted, with a peak on the word it leans on: the last one that carries
  meaning, or the one the script puts in stars ("*They* will!").

The melody is moved with pitch-synchronous overlap-add (TD-PSOLA: Moulines and Charpentier,
1990) on a pitch track made the way Praat makes it (Boersma, 1993). A sentence that is lively
enough already is not touched at all.
"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Any

import numpy as np

from mosvideo.pace import STOPS, parts, weight

Audio = np.ndarray[Any, Any]

# Seconds of rest between two sentences of a line. The takes keep 0.13 s of their own quiet.
REST = 0.55
REST_ASKED = 0.7  # after a question: time to think of the answer
STAR = re.compile(r"\*([^*\s][^*]*)\*")

# How far a sentence's melody has to reach, in semitones between its low and high notes
# (5th to 95th percentile), how far it may be stretched to get there, and how much higher the
# whole sentence is said. Measured on lesson 2, sentence by sentence: half reach 9.5 or more.
REACH = {"plain": 9.0, "asks": 10.0, "cheers": 13.0}
STRETCH = {"plain": 1.5, "asks": 1.5, "cheers": 1.7}
LIFT = {"plain": 0.0, "asks": 0.5, "cheers": 2.0}
PEAK = 5.0  # semitones on top of the lift, at the word a cheer leans on
LANDS = 5.0  # semitones under its middle, where a cheer ends
TOP = 10.0  # semitones over the voice's middle: higher is a squeak
LOUDER_DB = 1.5  # a cheer against the sentences around it
BRIGHTER_DB = 3.0  # and its upper half: a raised voice is brighter, not only louder

FRAME = 0.005  # seconds between two readings of the pitch
LOWEST, HIGHEST = 65.0, 500.0  # Hz
# Words a cheer does not lean on by itself.
SMALL = set(
    "a an the and or but so of to in on at for from by with is are was were be been it its this that "
    "these those you your we our they them he she his her i my me do does did not no will would can".split()
)


def bare(text: str) -> str:
    """The words without the stars."""
    return STAR.sub(r"\1", text)


def sentences(text: str) -> list[str]:
    """The line's sentences: what is said between two full stops (a colon is no full stop)."""
    out: list[str] = []
    rest = 0
    for m in STOPS.finditer(text):
        if not re.search(r"[:;]", m.group()):
            out.append(text[rest : m.end()].strip())
            rest = m.end()
    out.append(text[rest:].strip())
    return [s for s in out if s]


def mood(sentence: str) -> str:
    """How a sentence is meant, from the mark it ends with."""
    end = sentence.rstrip("\"”’) ")[-1:]
    return {"!": "cheers", "?": "asks"}.get(end, "plain")


def cut(text: str, take: Audio, rate: int) -> list[Audio] | None:
    """The line's sentences out of one take of the whole line; None when they cannot be told
    apart, because the voice did not rest between them."""
    found = parts(bare(text), take, rate)
    if found is None:
        return None
    out: list[Audio] = []
    start = 0.0
    for i, (said, _, stop) in enumerate(found):
        last = i == len(found) - 1
        if not last and re.search(r"[:;][\"”’)]*\s*$", said):
            continue  # the same sentence goes on
        end = len(take) / rate if last else stop + 0.1
        out.append(_soft(take[int(start * rate) : int(end * rate)], rate))
        if not last:
            start = max(0.0, found[i + 1][1] - 0.03)
    return out


def _soft(x: Audio, rate: int) -> Audio:
    """The piece with no click where it was cut."""
    n = min(len(x) // 2, int(0.004 * rate))
    out = np.array(x, dtype=np.float32)
    if n:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        out[:n] *= ramp
        out[-n:] *= ramp[::-1]
    return out


def line(text: str, takes: list[Audio], rate: int) -> Audio:
    """The whole line: every sentence in its own mood, with a rest after each but the last."""
    said = sentences(text)
    if len(said) != len(takes):
        raise ValueError(f"{len(takes)} takes for the {len(said)} sentences of {text!r}")
    out: list[Audio] = []
    for i, (sentence, take) in enumerate(zip(said, takes, strict=True)):
        out.append(shape(sentence, take, rate))
        if i < len(said) - 1:
            rest = REST_ASKED if mood(sentence) == "asks" else REST
            out.append(np.zeros(int(rest * rate), np.float32))
    return np.concatenate(out)


# --- the melody -------------------------------------------------------------------------------


def pitch(x: Audio, rate: int) -> Audio:
    """The voice's pitch every FRAME seconds, in Hz; 0 where it has none (Boersma 1993: the
    signal's autocorrelation over its window's own, and the smoothest path through the
    candidates)."""
    n = int(3 * rate / LOWEST)
    size = 2 ** int(np.ceil(np.log2(2 * n)))
    window = np.hanning(n)
    own = np.fft.irfft(np.abs(np.fft.rfft(window, size)) ** 2)[:n]
    own = own / own[0]
    padded = np.concatenate([np.zeros(n // 2), np.asarray(x, np.float64), np.zeros(n)])
    count = int(len(x) / rate / FRAME) + 1
    at = (np.arange(count) * FRAME * rate).astype(int)
    frames = padded[at[:, None] + np.arange(n)]
    frames = (frames - frames.mean(axis=1, keepdims=True)) * window
    power = np.abs(np.fft.rfft(frames, size, axis=1)) ** 2
    auto = np.fft.irfft(power, axis=1)[:, :n]
    loud = np.sqrt(auto[:, 0])
    auto = auto / np.maximum(auto[:, :1], 1e-12) / np.maximum(own, 1e-3)
    short, long = int(rate / HIGHEST), int(rate / LOWEST)
    keep = 6
    hz = np.zeros((count, keep))  # candidate 0: no pitch
    good = np.zeros((count, keep))
    good[:, 0] = 0.45 + np.maximum(0.0, 2.0 - (loud / max(float(loud.max()), 1e-9)) / 0.03)
    for i in range(count):
        a = auto[i, short - 1 : long + 2]
        tops = np.flatnonzero((a[1:-1] > a[:-2]) & (a[1:-1] >= a[2:]) & (a[1:-1] > 0.3)) + 1
        best = tops[np.argsort(-(a[tops] - 0.01 * np.log2(tops + short)))][: keep - 1]
        for k, j in enumerate(best, 1):
            left, mid, right = a[j - 1], a[j], a[j + 1]
            shift = 0.5 * (left - right) / min(-1e-9, left - 2 * mid + right)
            lag = j + short - 1 + shift
            hz[i, k] = rate / lag
            good[i, k] = mid - 0.02 * np.log2(LOWEST * lag / rate + 1)
        good[i, len(best) + 1 :] = -9.0
    # The best path: a jump of an octave, or in and out of the voice, has its price.
    total = good[0].copy()
    back = np.zeros((count, keep), int)
    for i in range(1, count):
        a, b = hz[i - 1][:, None], hz[i][None, :]
        both = (a > 0) & (b > 0)
        jump = np.where(both, 0.6 * np.abs(np.log2(np.maximum(a, 1) / np.maximum(b, 1))), 0.14)
        jump = np.where((a == 0) & (b == 0), 0.0, jump)
        score = total[:, None] - jump
        back[i] = score.argmax(axis=0)
        total = score.max(axis=0) + good[i]
    path = np.zeros(count, int)
    path[-1] = int(total.argmax())
    for i in range(count - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return np.asarray(hz[np.arange(count), path])


def reach(hz: Audio) -> float:
    """Semitones between a melody's low and high notes; 0 for a take with hardly any voice."""
    v = hz[hz > 0]
    if len(v) < 8:
        return 0.0
    low, high = np.percentile(v, [5, 95])
    return float(12 * np.log2(high / low))


def _leans(sentence: str, x: Audio, hz: Audio, rate: int) -> float:
    """When the word a cheer leans on is at its loudest, in seconds."""
    text = bare(sentence)
    starred = STAR.search(sentence)
    words = list(re.finditer(r"\S+", text))
    if starred:
        a, b = starred.start(), starred.start() + len(starred.group(1))
    else:
        full = [w for w in words if re.sub(r"[^\w]", "", w.group().lower()) not in SMALL] or words
        a, b = full[-1].span()
    whole = weight(text)
    total = len(x) / rate
    start, stop = total * weight(text[:a]) / whole, total * weight(text[:b]) / whole
    near = [
        (float(np.sqrt(np.mean(x[max(0, i - 240) : i + 240] ** 2))), i / rate)
        for f in np.flatnonzero(hz > 0)
        if start - 0.05 <= (i := int(f * FRAME * rate)) / rate <= stop
    ]
    return max(near)[1] if near else (start + stop) / 2


def _melody(sentence: str, x: Audio, hz: Audio, rate: int) -> Audio | None:
    """The pitch the sentence should have; None when it is lively enough as it was said."""
    kind = mood(sentence)
    voiced = hz > 0
    if voiced.sum() < 8:
        return None
    has = reach(hz)
    wider = float(np.clip(REACH[kind] / max(has, 0.1), 1.0, STRETCH[kind]))
    if wider < 1.05 and kind != "cheers":
        return None
    middle = float(np.median(hz[voiced]))
    notes = np.where(voiced, 12 * np.log2(np.maximum(hz, 1.0) / middle), 0.0) * wider
    if kind == "cheers":
        t = np.arange(len(hz)) * FRAME
        peak = _leans(sentence, x, hz, rate)
        off = t - peak
        # It climbs to the word it leans on, stands on it, and lands: down is what makes up high.
        climb = np.clip(t / max(peak, 0.05), 0.0, 1.0)
        land = np.clip((off - 0.08) / max(0.12, len(x) / rate - peak - 0.16), 0.0, 1.0)
        notes += LIFT[kind] * climb - (LIFT[kind] + LANDS) * land
        notes += PEAK * np.exp(-0.5 * (off / np.where(off < 0, 0.10, 0.14)) ** 2)
    else:
        notes += LIFT[kind]
    # A soft ceiling, so a word that was high already does not squeak.
    over = notes > TOP - 3
    notes = np.where(over, TOP - 3 + 3 * np.tanh((notes - TOP + 3) / 3), notes)
    return np.asarray(np.where(voiced, middle * 2 ** (notes / 12), 0.0))


def _marks(x: Audio, hz: Audio, rate: int) -> list[tuple[int, int, bool]]:
    """One mark a period through the voice, and one every 5 ms outside it: (sample, distance
    to the next, in the voice)."""
    out: list[tuple[int, int, bool]] = []
    step = int(FRAME * rate)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], (hz > 0).astype(int), [0]])))
    at = 0
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        first, last = a * step, min(len(x) - 1, b * step)
        out += [(i, step, False) for i in range(at, first, step)]

        def period(i: float, a: int = a, b: int = b) -> int:
            return int(rate / hz[min(b - 1, max(a, round(i / step)))])

        mid = (first + last) // 2
        p = period(mid)
        lo = max(first, mid - p)
        begin = lo + int(np.argmax(np.abs(x[lo : mid + p]))) if mid + p > lo else mid
        run = [begin]
        for way in (-1, 1):
            here = begin
            while True:
                p = period(here)
                want = here + way * p
                if not first <= want <= last:
                    break
                here = _alike(x, here, want, p)
                run.append(here)
        run = sorted(set(run))
        for i, j in pairwise(run):
            out.append((i, j - i, True))
        out.append((run[-1], period(run[-1]), True))
        at = run[-1] + period(run[-1])
    out += [(i, step, False) for i in range(at, len(x), step)]
    return sorted(out)


def _alike(x: Audio, here: int, want: int, p: int) -> int:
    """The sample near `want` whose period looks most like the one at `here`."""
    h = p // 2
    if here - h < 0 or here + h >= len(x):
        return want
    model = x[here - h : here + h]
    best, where = -2.0, want
    for i in range(want - p // 6, want + p // 6 + 1):
        if i - h < 0 or i + h > len(x):
            continue
        piece = x[i - h : i + h]
        score = float(model @ piece) / (float(np.sqrt((model @ model) * (piece @ piece))) + 1e-9)
        if score > best:
            best, where = score, i
    return where


def sing(x: Audio, hz: Audio, wanted: Audio, rate: int) -> Audio:
    """The take with its pitch `hz` moved to `wanted`, as long as it was."""
    x = np.asarray(x, np.float64)
    marks = _marks(x, hz, rate)
    where = np.array([m[0] for m in marks])
    out = np.zeros(len(x) + rate)
    mass = np.zeros(len(x) + rate)
    step = FRAME * rate
    t = float(where[0])
    while t < len(x):
        k = int(np.searchsorted(where, t))
        if k == len(where) or (k > 0 and t - where[k - 1] < where[k] - t):
            k -= 1
        centre, gap, voiced = marks[k]
        before = centre - marks[k - 1][0] if k else gap
        left, right = max(8, min(before, 2 * gap)), max(8, gap)
        a, b = centre - left, centre + right
        ramp = np.concatenate([np.hanning(2 * left + 1)[:left], np.hanning(2 * right + 1)[right:-1]])
        lo, hi = max(0, a), min(len(x), b)
        ramp = ramp[lo - a : len(ramp) - (b - hi)]
        to = round(t) - (centre - lo)
        cut_off = max(0, -to)
        piece = x[lo + cut_off : hi] * ramp[cut_off:]
        to = max(0, to)
        out[to : to + len(piece)] += piece
        mass[to : to + len(piece)] += ramp[cut_off:]
        if voiced:
            f = min(len(hz) - 1, round(t / step))
            now, then = hz[f], wanted[f]
            t += gap * (now / then if now > 0 and then > 0 else 1.0)
        else:
            t += gap
    return np.asarray(out[: len(x)] / np.maximum(mass[: len(x)], 0.35), np.float32)


def shape(sentence: str, take: Audio, rate: int) -> Audio:
    """The take in the sentence's mood; the take itself when it is lively enough."""
    x = np.asarray(take, np.float32)
    hz = pitch(x, rate)
    wanted = _melody(sentence, x, hz, rate)
    if wanted is None:
        return x
    y = sing(x, hz, wanted, rate)
    level = float(np.sqrt(np.mean(x**2)) / max(1e-9, np.sqrt(np.mean(y**2))))
    if mood(sentence) == "cheers":
        f = np.fft.rfftfreq(len(y), 1 / rate)
        up = 10 ** (BRIGHTER_DB / 20 / (1 + (1800 / np.maximum(f, 1)) ** 4))
        y = np.fft.irfft(np.fft.rfft(y) * up, len(y))
        level = float(np.sqrt(np.mean(x**2)) / max(1e-9, np.sqrt(np.mean(y**2)))) * 10 ** (LOUDER_DB / 20)
    return np.asarray(np.clip(y * level, -0.99, 0.99), np.float32)
