"""Background music made by this script alone (no samples, no outside rights).

A warm, grown-up bed under the voice: soft pads on seventh and ninth chords, a round low
bass, a quiet mallet pattern; "bright" adds a soft pulse, "upbeat" a faster four-on-the-floor
groove with off-beat plucks (owner 2026-12-21: "use the right energy music"). Nothing above C6, no noise
swooshes (the owner disliked both on the landing film). Any length; deterministic per seed.
"""

from __future__ import annotations

import numpy as np

RATE = 24_000

# MIDI note numbers per chord (A minor to C major family): Am9, Fmaj7, Cadd9, G6/B, Dm9, Am7, Fmaj9, Gsus
PROGRESSIONS = {
    "calm": [
        [45, 57, 60, 64, 71],
        [41, 57, 60, 64, 69],
        [48, 55, 60, 62, 64],
        [47, 55, 59, 62, 64],
        [38, 57, 60, 62, 65],
        [45, 55, 60, 64, 67],
        [41, 57, 60, 64, 67],
        [43, 55, 60, 62, 67],
    ],
    "bright": [[48, 55, 60, 64, 67], [45, 57, 60, 64, 71], [41, 57, 60, 65, 69], [43, 55, 59, 62, 67]],
    # D major, I-V-vi-IV with added ninths: lifting, one chord a bar.
    "upbeat": [[38, 57, 62, 66, 69], [45, 57, 61, 64, 71], [47, 54, 59, 62, 66], [43, 55, 59, 62, 69]],
}
BPM = {"calm": 84.0, "bright": 98.0, "upbeat": 112.0}
# How each mood suits a video (FORMAT.md): calm for thinking and rules, bright for showing the
# app, upbeat for channels, ideas and making things.


def hz(note: float) -> float:
    return float(440.0 * 2 ** ((note - 69) / 12))


def _env(n: int, attack: float, release: float) -> np.ndarray:
    e = np.ones(n, dtype=np.float32)
    a, r = int(attack * RATE), int(release * RATE)
    if a:
        e[: min(a, n)] = np.linspace(0, 1, min(a, n)) ** 2
    if r:
        e[max(0, n - r) :] *= np.linspace(1, 0, min(r, n)) ** 1.5
    return e


def _tone(freq: float, dur: float, harmonics: tuple[float, ...] = (1.0,), detune: float = 0.0) -> np.ndarray:
    t = np.arange(int(dur * RATE), dtype=np.float32) / RATE
    out = np.zeros_like(t)
    for k, amp in enumerate(harmonics, start=1):
        if freq * k > 1046.5 * 2.2:  # keep the colour soft
            break
        out += amp * np.sin(2 * np.pi * freq * k * (1 + detune) * t + k)
    return out


def generate(seconds: float, mood: str = "calm", seed: int = 0) -> np.ndarray:
    """Stereo float32 (n, 2) at 24 kHz, peaking near -6 dBFS."""
    rng = np.random.default_rng(seed)
    beat = 60.0 / BPM.get(mood, 84.0)
    bar = 4 * beat
    chord_len = bar if mood == "upbeat" else 2 * bar
    n = int((seconds + 2) * RATE)
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    prog = PROGRESSIONS.get(mood, PROGRESSIONS["calm"])
    offset = int(rng.integers(0, len(prog)))

    def add(x: np.ndarray, at: float, pan: float = 0.0, gain: float = 1.0) -> None:
        i = int(at * RATE)
        if i >= n:
            return
        x = x[: n - i] * gain
        left[i : i + len(x)] += x * np.float32(np.sqrt(0.5 * (1 - pan)))
        right[i : i + len(x)] += x * np.float32(np.sqrt(0.5 * (1 + pan)))

    t = 0.0
    c = 0
    while t < seconds + 1:
        chord = prog[(c + offset) % len(prog)]
        # Pad: upper chord tones, slow swell, slightly detuned left and right.
        for note in chord[1:]:
            d = chord_len + 1.2
            e = _env(int(d * RATE), 1.1, 1.6)
            add(_tone(hz(note), d, (1.0, 0.18, 0.05), +0.0018) * e, t, -0.45, 0.050)
            add(_tone(hz(note), d, (1.0, 0.18, 0.05), -0.0018) * e, t, +0.45, 0.050)
        # Bass: the root, round, on the first and third beat of each bar.
        root = hz(chord[0] - 12 if chord[0] > 44 else chord[0])
        for b in range(int(chord_len / beat)):
            if b % 2 == 0:
                d = beat * 1.9
                x = _tone(root, d, (1.0, 0.35, 0.08)) * np.exp(-np.arange(int(d * RATE)) / RATE * 1.6).astype(
                    np.float32
                )
                add(x * _env(len(x), 0.012, 0.25), t + b * beat, 0.0, 0.16)
        # Mallet: chord tones in a gentle pattern (eighths for bright, quarters for calm).
        step = beat / 2 if mood in ("bright", "upbeat") else beat
        pattern = [1, 3, 2, 4, 3, 2, 4, 1]
        for k in range(int(chord_len / step)):
            if mood == "calm" and k % 4 == 3:
                continue
            note = chord[pattern[k % len(pattern)] % len(chord)] + 12
            if note > 84:
                note -= 12
            d = 1.4
            x = _tone(hz(note), d, (1.0, 0.0, 0.12, 0.0, 0.03)) * np.exp(
                -np.arange(int(d * RATE)) / RATE * 4.5
            ).astype(np.float32)
            add(
                x * _env(len(x), 0.004, 0.2),
                t + k * step,
                float(rng.uniform(-0.5, 0.5)),
                0.045 if mood == "calm" else 0.05,
            )
        if mood == "upbeat":
            # A soft four-on-the-floor kick, an off-beat chord pluck and a bass that pushes on
            # the "and" of two: energy without anything sharp or loud above the voice.
            for b in range(int(chord_len / beat)):
                d = 0.30
                tt = np.arange(int(d * RATE), dtype=np.float32) / RATE
                f = 50 + 80 * np.exp(-tt * 30)
                kick = np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-tt * 10)
                add(kick.astype(np.float32), t + b * beat, 0.0, 0.11)
                d = 0.22
                pluck = sum(_tone(hz(nt), d, (1.0, 0.25, 0.06)) for nt in chord[2:]) * np.exp(
                    -np.arange(int(d * RATE)) / RATE * 14
                ).astype(np.float32)
                add(
                    pluck * _env(len(pluck), 0.003, 0.08),
                    t + b * beat + beat / 2,
                    0.2 if b % 2 else -0.2,
                    0.030,
                )
            d = beat * 0.9
            push = _tone(root, d, (1.0, 0.35, 0.08)) * np.exp(-np.arange(int(d * RATE)) / RATE * 2.5).astype(
                np.float32
            )
            add(push * _env(len(push), 0.01, 0.15), t + 1.5 * beat, 0.0, 0.12)
        if mood == "bright":
            for b in range(int(chord_len / beat)):
                d = 0.32
                tt = np.arange(int(d * RATE), dtype=np.float32) / RATE
                f = 48 + 70 * np.exp(-tt * 28)
                kick = np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-tt * 9)
                add(kick.astype(np.float32), t + b * beat, 0.0, 0.10 if b % 2 == 0 else 0.05)
        t += chord_len
        c += 1

    mix = np.stack([left, right], axis=1)[: int(seconds * RATE)]
    fade_in, fade_out = int(1.5 * RATE), int(3.0 * RATE)
    mix[:fade_in] *= np.linspace(0, 1, min(fade_in, len(mix)))[:, None]
    mix[-fade_out:] *= np.linspace(1, 0, min(fade_out, len(mix)))[:, None] ** 1.3
    peak = float(np.max(np.abs(mix))) or 1.0
    return (mix * (0.5 / peak)).astype(np.float32)
