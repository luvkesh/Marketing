"""Speaks the lines: the site's voice recipe (voice/README.md in the project files).

English is Kokoro v1.0 through kokoro-onnx with misaki, voice "site" (af_heart's sound with
af_sarah's livelier melody) at speed 1.05. The other languages use Kokoro's own voice for
that language, pronounced by espeak-ng (bundled with kokoro-onnx). Takes are cached by what
was said and how, so a rebuild only records new or changed lines.

Hindi is Amazon Polly's generative voice Kiara (owner 2026-12-20: "the Hindi voice back is
not good"; Kokoro's Hindi is espeak's pronunciation with an English-trained voice). Kiara is
bilingual Indian English and Hindi, so the English words in a Hindi line (WhatsApp,
AutoGrow X) are said the way people in India say them. It needs AWS credentials with
polly:SynthesizeSpeech (CI has them through the staging deploy role); without them the build
falls back to Kokoro and says so, and such a take is cached under its own key.
Docs: https://docs.aws.amazon.com/polly/latest/dg/generative-voices.html (read 2026-12-20).
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

RATE = 24_000
MODELS = Path(os.environ.get("MOSVIDEO_MODELS", Path(__file__).resolve().parents[1] / ".cache/models"))
CACHE = Path(os.environ.get("MOSVIDEO_VOICE_CACHE", Path(__file__).resolve().parents[1] / ".cache/voice"))
LIFT = 1.25


POLLY_REGION = os.environ.get("MOSVIDEO_POLLY_REGION", "ap-southeast-1")


@dataclass(frozen=True)
class Voice:
    name: str  # a Kokoro voice, "site", or a Polly voice
    lang: str  # kokoro-onnx / espeak language, "en-us" through misaki, or Polly's language code
    speed: float
    engine: str = "kokoro"  # or "polly" (generative)
    fallback: Voice | None = None  # used when the engine cannot be reached


VOICES: dict[str, Voice] = {
    "en": Voice("site", "en-us", 1.05),
    "hi": Voice("Kiara", "hi-IN", 1.0, "polly", Voice("hf_alpha", "hi", 1.0)),
    "es": Voice("ef_dora", "es", 1.0),
    "fr": Voice("ff_siwis", "fr-fr", 1.0),
    "it": Voice("if_sara", "it", 1.0),
    "pt": Voice("pf_dora", "pt-br", 1.0),
    "ja": Voice("jf_alpha", "ja", 1.0),
    "zh": Voice("zf_xiaobei", "cmn", 1.0),
}

_kokoro: Any = None
_g2p: Any = None
# Words the English dictionary lacks, in its own phonemes (American, like the voice).
LEXICON = {
    "enquiries": "ˈɪnkwˌIɹiz",
    "enquiry": "ˈɪnkwˌIɹi",
    "copied": "kˈɑpid",
    "lookalike": "lˈʊkəlˌIk",
    "shortlist": "ʃˈɔɹtlˌɪst",
    "offsite": "ˌɔfsˈIt",
    "munnar": "mʊnˈɑɹ",
    "alleppey": "əlˈɛpi",
}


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


_polly: Any = None


def polly_ready() -> bool:
    """Whether AWS credentials are at hand for Polly."""
    try:
        import boto3

        return boto3.Session().get_credentials() is not None
    except Exception:  # noqa: BLE001 - no boto3 or no credentials: not ready
        return False


def _say_polly(text: str, voice: Voice) -> np.ndarray:
    global _polly
    if _polly is None:
        import boto3

        _polly = boto3.client("polly", region_name=POLLY_REGION)
    out = _polly.synthesize_speech(
        Engine="generative",
        VoiceId=voice.name,
        LanguageCode=voice.lang,
        OutputFormat="mp3",
        SampleRate=str(RATE),
        Text=text,
    )
    mp3 = out["AudioStream"].read()
    pcm = subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "pipe:1",
        ],
        input=mp3,
        capture_output=True,
        check=True,
    ).stdout
    x = np.frombuffer(pcm, dtype=np.float32).copy()
    # The generative engine can stop early or run on (its docs say so): a take far shorter or
    # longer than the words need is refused rather than put in a film.
    words = max(1, len(text.split()))
    if not 0.12 * words < len(x) / RATE < 1.2 * words + 1.5:
        raise ValueError(f"Polly take of {len(x) / RATE:.1f} s for {words} words: {text!r}")
    return _trim(x)


def _say(text: str, voice: Voice) -> np.ndarray:
    if voice.engine == "polly":
        return _say_polly(text, voice)
    k = _model()
    if voice.lang == "en-us":
        global _g2p
        if _g2p is None:
            from misaki import en

            _g2p = en.G2P(trf=False, british=False, fallback=None)
        phonemes, tokens = _g2p(text)
        for t in tokens:
            if t.phonemes is None and t.text.lower() in LEXICON:
                t.phonemes = LEXICON[t.text.lower()]
        missing = [t.text for t in tokens if t.phonemes is None]
        if missing:
            raise ValueError(f"no pronunciation for {missing} in {text!r}: add it to LEXICON")
        phonemes = "".join((t.phonemes or "") + t.whitespace for t in tokens).strip()
        samples, rate = k.create(phonemes, voice=_style(voice), speed=voice.speed, is_phonemes=True)
    else:
        samples, rate = k.create(text, voice=_style(voice), speed=voice.speed, lang=voice.lang)
    assert rate == RATE
    return _trim(np.asarray(samples, dtype=np.float32))


def voice_for(lang: str) -> Voice:
    """The language's voice, or its fallback when Polly cannot be reached."""
    v = VOICES[lang]
    if v.engine == "polly" and not polly_ready():
        if v.fallback is None:
            raise RuntimeError(f"{lang}: Polly needs AWS credentials")
        print(f"voice: no AWS credentials, so {lang} uses Kokoro {v.fallback.name} for now", file=sys.stderr)
        return v.fallback
    return v


def key(text: str, lang: str, v: Voice | None = None) -> str:
    v = v or VOICES[lang]
    engine = "kokoro-v1.0" if v.engine == "kokoro" else f"{v.engine}-generative"
    return hashlib.sha256(f"{engine}|{v.name}|{LIFT}|{v.lang}|{v.speed}|{text}".encode()).hexdigest()[:20]


def speak(text: str, lang: str) -> np.ndarray:
    """One line, 24 kHz mono float32, silence trimmed; from the cache when said before."""
    v = voice_for(lang)
    path = CACHE / lang / f"{key(text, lang, v)}.flac"
    if path.exists():
        x, _ = sf.read(path, dtype="float32")
        return np.asarray(x, dtype=np.float32)
    x = _say(text, v)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, x, RATE)
    return x
