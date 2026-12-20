"""The sound track for one language: the voice lines where the plan puts them, the music
under them (lower still while someone speaks), soft tuned clicks and key taps, brought to
-16 LUFS with ffmpeg's two-pass loudness filter."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from mosvideo import music
from mosvideo.plan import Plan, typing_time

RATE = 24_000
VOICE_RMS_DB = -20.0
MUSIC_UNDER_DB = -10.0  # music level against the voice, in the gaps
DUCK_DB = -7.0  # extra dip while a line is spoken


def _db(x: float) -> float:
    return float(10 ** (x / 20))


def _tick(freq: float, dur: float = 0.09, gain: float = 0.12) -> np.ndarray:
    t = np.arange(int(dur * RATE), dtype=np.float32) / RATE
    body = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * freq * 2.01 * t)
    return (body * np.exp(-t * 55) * gain).astype(np.float32)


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

    sfx = np.zeros(n, np.float32)
    rng = np.random.default_rng(seed)
    for sp in plan.scenes:
        for ev_cue in sp.events:
            do = ev_cue.ev["do"]
            if do in ("click", "select", "upload"):
                x = _tick(659.3, 0.14, 0.06)
                x[: int(0.09 * RATE)] += _tick(1318.5)
                i = int(ev_cue.t * RATE)
                sfx[i : i + len(x)] += x[: n - i]
            if do == "type":
                dur = typing_time(ev_cue.ev.get("text", ""))
                k = ev_cue.t + 0.08
                while k < ev_cue.t + dur:
                    x = _tick(float(rng.choice([1567.98, 1760.0, 1975.5])), 0.05, 0.05)
                    i = int(k * RATE)
                    sfx[i : i + len(x)] += x[: n - i]
                    k += float(rng.uniform(0.07, 0.12))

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

    out = bed + (voice + sfx)[:, None]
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
    cues = [plan.title_line] + [c for sp in plan.scenes for c in sp.lines]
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
