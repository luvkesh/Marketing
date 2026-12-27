"""The sound track for one language: the voice lines where the plan puts them, the music
under them (lower still while someone speaks), soft tuned clicks and key taps, brought to
-16 LUFS with ffmpeg's two-pass loudness filter."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from mosvideo import motion, music, sfx
from mosvideo.plan import Plan, ScenePlan, typing_time

RATE = 24_000
VOICE_RMS_DB = -20.0
MUSIC_UNDER_DB = -10.0  # music level against the voice, in the gaps
DUCK_DB = -7.0  # extra dip while a line is spoken


def _db(x: float) -> float:
    return float(10 ** (x / 20))


# Owner 2026-12-20: "The sound effects on clicking ... are poooooor! Pls ensure subtle sounds.
# Not such loud and long sounds." A click is one soft tap of 35 ms, well under the voice
# (its peak about 7 dB below the voice's average); key taps are quieter still and stop
# after TYPING_MAX seconds however long the text.
CLICK_GAIN = 0.035
KEY_GAIN = 0.011
TYPING_MAX = 1.2


def _tick(freq: float, dur: float = 0.035, gain: float = CLICK_GAIN, decay: float = 160.0) -> np.ndarray:
    t = np.arange(int(dur * RATE), dtype=np.float32) / RATE
    body = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2.01 * t)
    # A 2 ms fade in, so the tap has no hard edge.
    attack = np.minimum(1.0, t / 0.002)
    return (body * attack * np.exp(-t * decay) * gain).astype(np.float32)


def acted(sp: ScenePlan, lang: str) -> dict[str, Any] | None:
    """An acted scene's data with its moments in seconds from the scene's start; else None."""
    m = sp.scene.motion
    if m is None or m.template != "story":
        return None
    said = [motion.Said(round(c.start - sp.start, 3), c.dur, c.text, c.said) for c in sp.lines]
    data: dict[str, Any] = motion.timed(m.data, said, lang)
    return data


def mix(
    plan: Plan, lines: dict[str, list[np.ndarray]], title: np.ndarray, mood: str, seed: int, work: Path
) -> Path:
    n = int((plan.total + 0.5) * RATE)
    voice = np.zeros(n, np.float32)
    speaking = np.zeros(n, np.float32)

    def place(x: np.ndarray, at: float) -> None:
        i = int(at * RATE)
        voice[i : i + len(x)] += x[: n - i]
        speaking[max(0, i - int(0.12 * RATE)) : i + len(x) + int(0.18 * RATE)] = 1.0

    place(title, plan.title_line.start)
    for sp in plan.scenes:
        for cue, x in zip(sp.lines, lines[sp.scene.id], strict=True):
            place(x, cue.start)
    rms = float(np.sqrt(np.mean(voice[speaking > 0] ** 2))) if speaking.any() else 1.0
    voice *= _db(VOICE_RMS_DB) / max(rms, 1e-6)

    effects = np.zeros(n, np.float32)
    rng = np.random.default_rng(seed)
    for sp in plan.scenes:
        for sound in sfx.cues(acted(sp, plan.lang) or {}):
            x = sfx.make(sound, RATE, _db(VOICE_RMS_DB))
            i = int((sp.start + sound.t) * RATE)
            effects[i : i + len(x)] += x[: max(0, n - i)]
        for ev_cue in sp.events:
            do = ev_cue.ev["do"]
            if do in ("click", "select", "upload"):
                x = _tick(987.8)
                i = int(ev_cue.t * RATE)
                effects[i : i + len(x)] += x[: n - i]
            if do == "type":
                dur = min(TYPING_MAX, typing_time(ev_cue.ev.get("text", "")))
                k = ev_cue.t + 0.08
                while k < ev_cue.t + dur:
                    freq = float(rng.choice([1396.9, 1568.0, 1760.0]))
                    x = _tick(freq, 0.02, KEY_GAIN * float(rng.uniform(0.7, 1.0)), 250.0)
                    i = int(k * RATE)
                    effects[i : i + len(x)] += x[: n - i]
                    k += float(rng.uniform(0.11, 0.17))

    bed = np.zeros((n, 2), np.float32)
    if mood != "none":
        m = music.generate(plan.total + 0.5, mood, seed)
        bed[: len(m)] = m[:n]
        m_rms = float(np.sqrt(np.mean(bed**2))) or 1.0
        bed *= _db(VOICE_RMS_DB + MUSIC_UNDER_DB) / m_rms
        # Smooth duck: 150 ms ramps.
        k = int(0.15 * RATE)
        env = np.convolve(speaking, np.ones(k) / k, mode="same")
        bed *= (1 - env * (1 - _db(DUCK_DB)))[:, None]

    out = bed + (voice + effects)[:, None]
    raw = work / "mix-raw.wav"
    sf.write(raw, out, RATE, subtype="FLOAT")
    final = work / "mix.wav"
    _loudnorm(raw, final)
    return final


def _loudnorm(src: Path, dst: Path) -> None:
    target = "I=-16:TP=-1.5:LRA=11"
    probe = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(src),
            "-af",
            f"loudnorm={target}:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    text = probe.stderr
    m = json.loads(text[text.rindex("{") : text.rindex("}") + 1])
    af = (
        f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
        f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", af, "-ar", "48000", str(dst)],
        check=True,
    )


def vtt(plan: Plan, chapter_titles: list[str]) -> tuple[str, str]:
    """Subtitles (one cue per line) and chapter marks, as WebVTT."""

    def ts(x: float) -> str:
        h, r = divmod(max(0.0, x), 3600)
        m, s = divmod(r, 60)
        return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"

    subs = ["WEBVTT", ""]
    cues = sorted([plan.title_line, *(c for sp in plan.scenes for c in sp.lines)], key=lambda c: c.start)
    for i, c in enumerate(cues, 1):
        subs += [str(i), f"{ts(c.start)} --> {ts(c.start + c.dur + 0.25)}", c.text, ""]
    chapters = ["WEBVTT", ""]
    starts: list[tuple[float, float, int]] = []
    for sp in plan.scenes:
        if sp.first_in_chapter:
            starts.append((sp.start, 0.0, sp.chapter))
    for i, (s, _, ci) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else plan.total
        chapters += [str(i + 1), f"{ts(s)} --> {ts(end)}", chapter_titles[ci], ""]
    return "\n".join(subs), "\n".join(chapters)
