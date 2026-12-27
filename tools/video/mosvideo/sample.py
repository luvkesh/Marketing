"""python -m mosvideo voice-sample <file>: some lines of a film in a voice that takes direction.

Makes one clip a language and voice, over the film's music, to be heard before any film
changes. The file (voice-samples/*.yaml) holds the words, how each is meant, and the voices;
or it names the file whose words it takes (`words`), and who speaks them (`by`)."""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import yaml

from mosvideo import eleven, gemini, music
from mosvideo.audio import DUCK_DB, MUSIC_UNDER_DB, VOICE_RMS_DB, _db, _loudnorm
from mosvideo.pace import rests

RATE = 24_000
LEAST = 0.6  # seconds: a voice's own rest of 0.3 s or more is a sentence's end, and at least this long


def spaced(x: np.ndarray[Any, Any], rate: int, least: float = LEAST) -> np.ndarray[Any, Any]:
    """The take with every rest between sentences at least `least` seconds long."""
    out, at = [], 0
    for a, b in rests(x, rate):
        if b - a < 0.3 or b - a >= least:
            continue
        mid = int((a + b) / 2 * rate)
        out += [x[at:mid], np.zeros(int((least - (b - a)) * rate), np.float32)]
        at = mid
    return np.concatenate([*out, x[at:]])


def over_music(x: np.ndarray[Any, Any], mood: str, seed: int) -> np.ndarray[Any, Any]:
    """The voice over the film's music, as loud against each other as in the films."""
    lead, tail = int(0.6 * RATE), int(1.2 * RATE)
    voice = np.concatenate([np.zeros(lead, np.float32), x, np.zeros(tail, np.float32)])
    level = np.sqrt(np.convolve(voice**2, np.ones(480) / 480, "same"))
    speaking = (level > 0.05 * level.max()).astype(np.float32)
    voice = voice * _db(VOICE_RMS_DB) / max(1e-6, float(np.sqrt(np.mean(voice[speaking > 0] ** 2))))
    bed = music.generate(len(voice) / RATE, mood, seed)[: len(voice)]
    bed = bed * _db(VOICE_RMS_DB + MUSIC_UNDER_DB) / (float(np.sqrt(np.mean(bed**2))) or 1.0)
    k = int(0.3 * RATE)
    duck = np.convolve(speaking, np.ones(k) / k, "same")
    n = len(bed)  # the music can be a sample shorter
    return np.asarray(bed * (1 - duck[:n] * (1 - _db(DUCK_DB)))[:, None] + voice[:n, None], np.float32)


def sample(path: Path, out: Path, show: bool = False) -> int:
    data = yaml.safe_load(path.read_text())
    if "words" in data:
        data["parts"] = yaml.safe_load(path.with_name(f"{data['words']}.yaml").read_text())["parts"]
    tagged = data.get("by") == "elevenlabs"
    if tagged and not os.environ.get(eleven.KEY):
        print(f"{path.stem}: skipped, there is no {eleven.KEY}")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for voice in data["voices"]:
        for lang in ("en", "hi"):
            how = "tag" if tagged else "feel"
            parts = [gemini.Part(p[lang], p.get(how, ""), p.get("then", "")) for p in data["parts"]]
            x, rate, model = eleven.say(parts, voice, lang) if tagged else gemini.say(parts, voice)
            if rate != RATE:
                n = int(len(x) * RATE / rate)
                x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
            name = f"{path.stem}-{lang}-{voice.lower()}"
            sf.write(out / f"{name}-voice.wav", x, RATE)
            raw, wav, mp3 = out / f"{name}-raw.wav", out / f"{name}.wav", out / f"{name}.mp3"
            sf.write(raw, over_music(spaced(x, RATE), data["music"], 7), RATE, subtype="FLOAT")
            _loudnorm(raw, wav)
            raw.unlink()
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-b:a", "96k", str(mp3)],
                check=True,
            )
            wav.unlink()
            print(f"{name}: {len(x) / RATE:.1f} s, spoken by {model}", flush=True)
            if show:  # the clip as text, for a reader who can open the run's log but not its files
                text = base64.b64encode(mp3.read_bytes()).decode()
                print(f"BEGIN {name}.mp3")
                print("\n".join(text[i : i + 1000] for i in range(0, len(text), 1000)))
                print(f"END {name}.mp3", flush=True)
    return 0
