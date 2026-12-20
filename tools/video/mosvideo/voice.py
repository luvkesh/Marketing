"""Speaks the lines: the site's voice recipe (voice/README.md in the project files).

English is Kokoro v1.0 through kokoro-onnx with misaki, voice "site" (af_heart's sound with
af_sarah's livelier melody) at speed 1.05. The other languages use Kokoro's own voice for
that language, pronounced by espeak-ng (bundled with kokoro-onnx). Takes are cached by what
was said and how, so a rebuild only records new or changed lines.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

RATE = 24_000
MODELS = Path(os.environ.get("MOSVIDEO_MODELS", Path(__file__).resolve().parents[1] / ".cache/models"))
CACHE = Path(os.environ.get("MOSVIDEO_VOICE_CACHE", Path(__file__).resolve().parents[1] / ".cache/voice"))
LIFT = 1.25


@dataclass(frozen=True)
class Voice:
    name: str  # a Kokoro voice, or "site"
    lang: str  # kokoro-onnx / espeak language, or "en-us" through misaki
    speed: float


VOICES: dict[str, Voice] = {
    "en": Voice("site", "en-us", 1.05),
    "hi": Voice("hf_alpha", "hi", 1.0),
    "es": Voice("ef_dora", "es", 1.0),
    "fr": Voice("ff_siwis", "fr-fr", 1.0),
    "it": Voice("if_sara", "it", 1.0),
    "pt": Voice("pf_dora", "pt-br", 1.0),
    "ja": Voice("jf_alpha", "ja", 1.0),
    "zh": Voice("zf_xiaobei", "cmn", 1.0),
}

_kokoro: Any = None
_g2p: Any = None


def _model() -> Any:
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro

        _kokoro = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
    return _kokoro


def _style(voice: Voice) -> Any:
    k = _model()
    if voice.name != "site":
        return voice.name
    heart, sarah = k.get_voice_style("af_heart"), k.get_voice_style("af_sarah")
    style = heart.copy()
    style[..., 128:] = heart[..., 128:] + LIFT * (sarah[..., 128:] - heart[..., 128:])
    return style


def _trim(x: np.ndarray) -> np.ndarray:
    loud = np.where(np.abs(x) > 0.01)[0]
    if not len(loud):
        return x
    return x[max(0, loud[0] - int(0.03 * RATE)) : loud[-1] + int(0.10 * RATE)]


def _say(text: str, voice: Voice) -> np.ndarray:
    k = _model()
    if voice.lang == "en-us":
        global _g2p
        if _g2p is None:
            from misaki import en

            _g2p = en.G2P(trf=False, british=False, fallback=None)
        phonemes, tokens = _g2p(text)
        missing = [t.text for t in tokens if t.phonemes is None]
        if missing:
            raise ValueError(f"no pronunciation for {missing} in {text!r}")
        samples, rate = k.create(phonemes, voice=_style(voice), speed=voice.speed, is_phonemes=True)
    else:
        samples, rate = k.create(text, voice=_style(voice), speed=voice.speed, lang=voice.lang)
    assert rate == RATE
    return _trim(np.asarray(samples, dtype=np.float32))


def key(text: str, lang: str) -> str:
    v = VOICES[lang]
    return hashlib.sha256(f"kokoro-v1.0|{v.name}|{LIFT}|{v.lang}|{v.speed}|{text}".encode()).hexdigest()[:20]


def speak(text: str, lang: str) -> np.ndarray:
    """One line, 24 kHz mono float32, silence trimmed; from the cache when said before."""
    path = CACHE / lang / f"{key(text, lang)}.flac"
    if path.exists():
        x, _ = sf.read(path, dtype="float32")
        return np.asarray(x, dtype=np.float32)
    x = _say(text, VOICES[lang])
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, x, RATE)
    return x
