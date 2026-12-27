"""Sound effects of acted scenes (motion/story.js): one short, soft, tuned sound for each thing
that lands, pops up, is stamped or counted, at the same moment as the picture (both read the
moments of mosvideo.motion.timed).

The owner's rules: "Pls ensure subtle sounds. Not such loud and long sounds" (2026-12-20), and of
an earlier film, "the video has too many monotonous swoosh sounds. Make all the sfx unique and
different." So nothing here is a whoosh, every kind of moment has its own instrument, and each
one steps through the notes of the chord as it comes back. The instruments are made of sine
waves (and a little noise for wood and coins), from the landing film's sound design; no
recordings from anywhere are used.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

Sound = np.ndarray[Any, np.dtype[np.float32]]
# The music's own notes (C major, five of them: they sit with every chord it plays).
NOTES = (523.25, 587.33, 659.26, 783.99, 880.0, 1046.5)
APART = 0.09  # two sounds nearer than this are heard as one: the more important one stays


@dataclass(frozen=True)
class Cue:
    t: float
    name: str
    step: int = 0  # which note, where a sound comes back


def _time(dur: float, rate: int) -> Any:
    return np.arange(int(dur * rate)) / rate


def _ends(x: Any, rate: int, attack: float = 0.002, release: float = 0.012) -> Any:
    """Soft ends: no sound starts or stops with a click."""
    a, r = max(1, int(attack * rate)), max(1, int(release * rate))
    x = x.copy()
    x[:a] *= np.linspace(0, 1, a) ** 2
    x[-r:] *= np.linspace(1, 0, r) ** 2
    return x


def _noise(n: int, lo: float, hi: float, rate: int) -> Any:
    """Noise between two pitches, the same in every run."""
    f = np.fft.rfft(np.random.default_rng(7).standard_normal(n))
    at = np.fft.rfftfreq(n, 1 / rate)
    out = np.fft.irfft(np.where((at >= lo) & (at <= hi), f, 0), n)
    return out / max(1e-9, float(np.abs(out).max()))


def _sweep(f: Any, rate: int) -> Any:
    return np.sin(2 * np.pi * np.cumsum(f) / rate)


def _pop(note: float, rate: int) -> Any:
    """Something comes up: a bubble, its note jumping up as it goes."""
    t = _time(0.11, rate)
    return _ends(_sweep(note * (1 + 0.9 * (t / 0.11) ** 1.6), rate) * np.exp(-t / 0.05), rate)


def _tick(note: float, rate: int) -> Any:
    """A soft wooden tick: a counter, a clock, a card being put down."""
    t = _time(0.05, rate)
    x = np.sin(2 * np.pi * note * 2 * t) * np.exp(-t / 0.006)
    return _ends(x + 0.6 * np.sin(2 * np.pi * note / 2 * t) * np.exp(-t / 0.012), rate, 0.0008)


def _thud(note: float, rate: int) -> Any:
    """Something heavy lands. A little warmth on top, so a phone's speaker gives it too."""
    t = _time(0.34, rate)
    f = 66 * (1 + 1.6 * np.exp(-t / 0.03))
    return _ends(
        np.tanh(1.8 * _sweep(f, rate) * np.exp(-t / 0.1))
        + 0.2 * np.sin(2 * np.pi * 198 * t) * np.exp(-t / 0.05),
        rate,
        0.003,
        0.03,
    )


def _knock(note: float, rate: int) -> Any:
    """Wood on wood: the gavel."""
    t = _time(0.16, rate)
    x = _noise(len(t), 700, 2600, rate) * np.exp(-t / 0.012) + 0.9 * np.sin(2 * np.pi * 330 * t) * np.exp(
        -t / 0.024
    )
    return _ends(x + 0.7 * np.sin(2 * np.pi * 118 * t) * np.exp(-t / 0.045), rate, 0.0008, 0.03)


def _stamp(note: float, rate: int) -> Any:
    """A rubber stamp coming down: a short thump and the paper under it."""
    t = _time(0.2, rate)
    x = np.tanh(1.6 * _sweep(98 * (1 + 0.9 * np.exp(-t / 0.018)), rate) * np.exp(-t / 0.05))
    return _ends(x + 0.35 * _noise(len(t), 1200, 3800, rate) * np.exp(-t / 0.014), rate, 0.001, 0.03)


def _flap(note: float, rate: int) -> Any:
    """One leaf of a departures board turning over: a dry click of card."""
    t = _time(0.045, rate)
    x = _noise(len(t), 1100, 3000, rate) * np.exp(-t / 0.006)
    return _ends(x + 0.5 * np.sin(2 * np.pi * note * 1.5 * t) * np.exp(-t / 0.008), rate, 0.0008)


def _clasp(note: float, rate: int) -> Any:
    """A luggage tag knocks once against the case: a hollow wooden tap."""
    t = _time(0.13, rate)
    x = np.sin(2 * np.pi * 620 * t) * np.exp(-t / 0.016) + 0.6 * np.sin(2 * np.pi * 248 * t) * np.exp(
        -t / 0.03
    )
    return _ends(x, rate, 0.001, 0.02)


def _strum(note: float, rate: int) -> Any:
    """A ribbon unrolls: three small plucked notes, the last one highest."""
    out = np.zeros(int(0.46 * rate))
    for i, f in enumerate((587.33, 739.99, 880.0)):
        t = _time(0.3, rate)
        x = _ends(
            sum(np.sin(2 * np.pi * k * f * t) * np.exp(-t * k / 0.07) / k**1.6 for k in (1, 2, 3)), rate
        )
        at = int(0.06 * i * rate)
        out[at : at + len(x)] += x
    return out


def _bell(note: float, rate: int) -> Any:
    """It is decided, it is right: a small glass bell."""
    t = _time(0.8, rate)
    bend = 1.0 * np.exp(-t / 0.1) * np.sin(2 * np.pi * note * 4 * t)
    return _ends(np.sin(2 * np.pi * note * 2 * t + bend) * np.exp(-t / 0.2), rate, 0.002, 0.08)


def _pluck(note: float, rate: int) -> Any:
    """An arrow finds its mark: a plucked string."""
    t = _time(0.3, rate)
    x = sum(np.sin(2 * np.pi * k * note / 2 * t) * np.exp(-t * k / 0.09) / k**1.2 for k in range(1, 7))
    return _ends(x, rate, 0.0015, 0.04)


def _coin(note: float, rate: int) -> Any:
    """One coin on another."""
    t = _time(0.16, rate)
    x = sum(
        np.sin(2 * np.pi * f * t) * np.exp(-t / d) for f, d in ((3520, 0.03), (4699, 0.022), (5920, 0.014))
    )
    return _ends(x * (1 + 0.04 * (note / 523 - 1)), rate, 0.0008, 0.03)


def _oh(note: float, rate: int) -> Any:
    """It turns out to be wrong: two round notes stepping down."""
    out = np.zeros(int(0.42 * rate))
    for at, f in ((0.0, 440.0), (0.13, 349.23)):
        t = _time(0.28, rate)
        x = _ends(
            np.sin(2 * np.pi * f * t) * np.exp(-t / 0.09)
            + 0.2 * np.sin(4 * np.pi * f * t) * np.exp(-t / 0.04),
            rate,
        )
        i = int(at * rate)
        out[i : i + len(x)] += x
    return out


def _cheer(note: float, rate: int) -> Any:
    """Four small notes going up, with the confetti."""
    out = np.zeros(int(0.62 * rate))
    for i, f in enumerate((523.25, 659.26, 783.99, 1046.5)):
        t = _time(0.36, rate)
        x = _ends(
            np.sin(2 * np.pi * f * t) * np.exp(-t / 0.1)
            + 0.25 * np.sin(2 * np.pi * f * 3 * t) * np.exp(-t / 0.03),
            rate,
        )
        k = int(0.075 * i * rate)
        out[k : k + len(x)] += x
    return out


# Each instrument, how loud it is against the voice's average (dB, by its loudest twentieth of a
# second), and how much it matters when two come at once.
SOUNDS: dict[str, tuple[Callable[[float, int], Any], float, int]] = {
    "pop": (_pop, -17.0, 3),
    "tick": (_tick, -21.0, 1),
    "thud": (_thud, -8.0, 6),
    "knock": (_knock, -9.0, 9),
    "stamp": (_stamp, -8.0, 8),
    "flap": (_flap, -20.0, 2),
    "clasp": (_clasp, -16.0, 7),
    "strum": (_strum, -15.0, 6),
    "bell": (_bell, -18.0, 4),
    "pluck": (_pluck, -13.0, 5),
    "coin": (_coin, -23.0, 2),
    "oh": (_oh, -14.0, 7),
    "cheer": (_cheer, -17.0, 4),
}


def _of_cast(a: dict[str, Any]) -> list[Cue]:
    out: list[Cue] = []
    t = a.get("t")
    if t is not None:
        if a.get("enter") == "drop":
            out.append(Cue(t + 0.41, "thud"))
        elif a.get("enter", "rise") in ("pop", "rise"):
            out.append(Cue(t + 0.05, "pop"))
    for x in a.get("acts") or []:
        if x["do"] == "swap":
            out.append(Cue(x["t"], "oh"))
        elif x["do"] == "swing":
            out.append(Cue(x["t"] + x.get("dur", 0.75), "knock"))
        elif x["do"] == "glow":
            out.append(Cue(x["t"] + 0.1, "bell"))
    return out


def _of_words(w: dict[str, Any]) -> list[Cue]:
    t, kind = w.get("t", 0.3), w.get("kind", "line")
    if kind == "bubble":
        return [Cue(t, "pop")]
    if kind == "card":
        return [Cue(t + 0.05, "tick")]
    if kind == "stamp" and w.get("style") == "board":
        # Heard for as long as its letters turn, and no more than seven times.
        n = min(7, max(2, len(str(w.get("text", "")).replace(" ", ""))))
        return [Cue(t + 0.2 + i * 0.1, "flap", i) for i in range(n)]
    if kind == "stamp" and w.get("style") in ("luggage", "ribbon"):
        return [Cue(t + 0.24, "clasp") if w["style"] == "luggage" else Cue(t + 0.1, "strum")]
    if kind == "stamp":
        return [Cue(t + 0.17, "stamp")]
    if kind == "count":
        # Quick at first and slower towards the number, as the count is drawn; then it stands.
        dur = float(w.get("dur", 1.4))
        steps = [Cue(t + dur * (1 - (1 - i / 9) ** 0.5), "tick", i) for i in range(1, 8)]
        return [*steps, Cue(t + dur * 0.86, "bell")]
    return []


def _of_effect(f: dict[str, Any]) -> list[Cue]:
    t, kind = f.get("t", 0.0), f["fx"]
    if kind == "coins":
        n, dur = f.get("n", 16), f.get("dur", 1.6)
        return [Cue(t + 0.8 + i / 8 * dur, "coin", i) for i in range(min(8, n))]
    if kind == "arrow":
        return [Cue(t + 0.32, "pluck")]
    if kind == "confetti":
        return [Cue(t, "cheer")]
    if kind == "lamp":
        return [Cue(t, "tick")]
    if kind == "paint" and f.get("style") == "wall":
        return [Cue(t + 0.12, "thud")]
    if kind == "posts":
        out = (
            [Cue(t + 0.3 + i / 9 * f.get("dur", 2.6), "tick", i) for i in range(9)]
            if f.get("n", 60) > 6
            else []
        )
        return [*out, Cue(f["choose"] + 0.5, "bell")] if "choose" in f else out
    if kind == "dial":
        return [Cue(s["t"] + s.get("dur", 1.0) * 0.8, "tick") for s in f.get("steps") or []]
    return []


def cues(data: dict[str, Any]) -> list[Cue]:
    """The sounds of one acted scene, whose moments are already seconds."""
    found = [c for a in data.get("cast") or [] for c in _of_cast(a)]
    found += [c for w in data.get("words") or [] for c in _of_words(w)]
    found += [c for f in data.get("fx") or [] for c in _of_effect(f)]
    # The one that matters more stays where two would be heard as one.
    found.sort(key=lambda c: (-SOUNDS[c.name][2], c.t))
    kept: list[Cue] = []
    for c in found:
        if c.t >= 0 and all(abs(c.t - k.t) >= APART for k in kept):
            kept.append(c)
    kept.sort(key=lambda c: c.t)
    # The next note each time the same sound comes back.
    count: dict[str, int] = {}
    out = []
    for c in kept:
        out.append(Cue(c.t, c.name, c.step or count.get(c.name, 0)))
        count[c.name] = count.get(c.name, 0) + 1
    return out


def make(cue: Cue, rate: int, voice_rms: float) -> Sound:
    """The sound itself, at its level under a voice of this average."""
    build, db, _ = SOUNDS[cue.name]
    x = build(NOTES[cue.step % len(NOTES)], rate)
    win = max(1, int(0.05 * rate))
    power = np.convolve(x**2, np.ones(win) / win, mode="full")
    loudest = float(np.sqrt(power.max())) or 1.0
    peak = float(np.abs(x).max()) or 1.0
    level = voice_rms * 10 ** (db / 20)
    # No peak may stand far above its level: short ticks and low thuds must not poke out.
    return np.asarray(x * min(level / loudest, level * 10 ** (12 / 20) / peak), np.float32)
