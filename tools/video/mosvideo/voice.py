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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from mosvideo import deliver, pace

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
    # Kokoro only: (sound, melody, lift) — one voice's sound with its melody moved toward and
    # past another's by `lift`, for more pitch movement (the "site" recipe).
    blend: tuple[str, str, float] | None = None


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

# The narrators a video can have (owner 2026-12-21: "use different voices and not the same
# ones over and over"). Each is an English voice and its Hindi partner of the same gender
# (Polly's two bilingual Indian voices). Chosen by measured liveliness: each English voice
# moves its pitch at least as much as af_heart (pitch spread 2.9 semitones on four marketing
# lines; site 3.9, bella 3.9, aoede 3.2, michael 4.0, fenrir 4.6) and Whisper hears every
# test line as written.
_KIARA = Voice("Kiara", "hi-IN", 1.0, "polly", Voice("hf_alpha", "hi", 1.0))
_ARJUN = Voice("Arjun", "hi-IN", 1.0, "polly", Voice("hm_omega", "hi", 1.0))
NARRATORS: dict[str, dict[str, Voice]] = {
    "heart": {"en": Voice("site", "en-us", 1.05), "hi": _KIARA},
    "bella": {"en": Voice("bella", "en-us", 1.05, blend=("af_bella", "af_sarah", 1.25)), "hi": _KIARA},
    "aoede": {"en": Voice("aoede", "en-us", 1.05, blend=("af_aoede", "af_sarah", 0.8)), "hi": _KIARA},
    "michael": {"en": Voice("michael", "en-us", 1.05, blend=("am_michael", "am_puck", 1.25)), "hi": _ARJUN},
    "fenrir": {"en": Voice("am_fenrir", "en-us", 1.05), "hi": _ARJUN},
}
# The voice's pace follows the music's energy (calm a touch slower, upbeat a touch quicker).
PACE = {"calm": 0.97, "bright": 1.0, "upbeat": 1.04, "none": 1.0}


def narrator_for(script_id: str, chosen: str = "") -> str:
    """The script's narrator, or one picked from its id so videos vary."""
    if chosen:
        if chosen not in NARRATORS:
            raise ValueError(f"unknown narrator {chosen!r}: one of {', '.join(NARRATORS)}")
        return chosen
    names = sorted(NARRATORS)
    return names[int(hashlib.sha256(script_id.encode()).hexdigest()[:8], 16) % len(names)]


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
    "mosseri": "məsˈɛɹi",
    "mysuru": "mˈIsʊɹu",
    "notified": "nˈOtᵻfˌId",
}


def _model() -> Any:
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro

        _kokoro = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
    return _kokoro


def _style(voice: Voice) -> Any:
    k = _model()
    blend = ("af_heart", "af_sarah", LIFT) if voice.name == "site" else voice.blend
    if blend is None:
        return voice.name
    sound, melody, lift = blend
    a, b = k.get_voice_style(sound), k.get_voice_style(melody)
    style = a.copy()
    style[..., 128:] = a[..., 128:] + lift * (b[..., 128:] - a[..., 128:])
    return style


def _trim(x: np.ndarray) -> np.ndarray:
    loud = np.where(np.abs(x) > 0.01)[0]
    if not len(loud):
        return x
    return x[max(0, loud[0] - int(0.03 * RATE)) : loud[-1] + int(0.10 * RATE)]


_polly: Any = None


def polly_ready() -> bool:
    """Whether AWS credentials are at hand for Polly. MOSVIDEO_POLLY=off says no (a machine
    whose AWS keys are for something else: the stand-in voice speaks, and the build says so)."""
    if os.environ.get("MOSVIDEO_POLLY", "").lower() == "off":
        return False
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


def voice_for(lang: str, narrator: str = "", music: str = "bright") -> Voice:
    """The language's voice (the narrator's, when it has one), at the music's pace, or its
    fallback when Polly cannot be reached."""
    v = NARRATORS.get(narrator, {}).get(lang) or VOICES[lang]
    if v.engine == "kokoro" and PACE.get(music, 1.0) != 1.0:
        v = replace(v, speed=round(v.speed * PACE[music], 3))
    if v.engine == "polly" and not polly_ready():
        if v.fallback is None:
            raise RuntimeError(f"{lang}: Polly needs AWS credentials")
        print(f"voice: no AWS credentials, so {lang} uses Kokoro {v.fallback.name} for now", file=sys.stderr)
        return v.fallback
    return v


def key(text: str, lang: str, v: Voice | None = None) -> str:
    v = v or VOICES[lang]
    engine = "kokoro-v1.0" if v.engine == "kokoro" else f"{v.engine}-generative"
    blend = f"|{v.blend}" if v.blend else ""
    return hashlib.sha256(f"{engine}|{v.name}|{LIFT}|{v.lang}|{v.speed}{blend}|{text}".encode()).hexdigest()[
        :20
    ]


def _line_key(text: str, v: Voice) -> str:
    """A finished line's own key: what was said, by whom, and how it was delivered."""
    how = hashlib.sha256((Path(deliver.__file__)).read_bytes() + Path(pace.__file__).read_bytes()).hexdigest()
    return hashlib.sha256(f"{how}|{key(text, v.lang, v)}".encode()).hexdigest()[:20]


def take_path(text: str, lang: str, narrator: str = "", music: str = "bright") -> Path:
    """Where the finished line is kept, and beside it what was heard in it."""
    return CACHE / lang / f"line-{_line_key(text, voice_for(lang, narrator, music))}.flac"


def _raw(text: str, lang: str, v: Voice) -> tuple[Path, bool]:
    path = CACHE / lang / f"{key(text, lang, v)}.flac"
    return path, path.exists()


def _take(text: str, lang: str, v: Voice) -> np.ndarray:
    """What the voice says when it is given these words; from the cache when said before."""
    path, there = _raw(text, lang, v)
    if there:
        x, _ = sf.read(path, dtype="float32")
        return np.asarray(x, dtype=np.float32)
    x = _say(text, v)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, x, RATE)
    return x


def raw_takes(text: str, lang: str, narrator: str = "", music: str = "bright") -> list[Path]:
    """The takes a line was made from, as far as they are kept."""
    v = voice_for(lang, narrator, music)
    pieces = [deliver.bare(text), *(deliver.bare(s) for s in deliver.sentences(text))]
    return [path for path, there in (_raw(p, lang, v) for p in dict.fromkeys(pieces)) if there]


def _sentences(text: str, lang: str, v: Voice) -> list[np.ndarray]:
    """A take for every sentence of the line."""
    alone = [deliver.bare(s) for s in deliver.sentences(text)]
    if v.engine == "polly" and len(alone) > 1:
        # This voice takes its feeling from the sentences around, so it says the whole line.
        if cut := deliver.cut(text, _take(deliver.bare(text), lang, v), RATE):
            return cut
    # Kokoro sinks through a long line, and starts afresh with every sentence of its own.
    return [_take(s, lang, v) for s in alone]


def speak(text: str, lang: str, narrator: str = "", music: str = "bright") -> np.ndarray:
    """One line, 24 kHz mono float32, silence trimmed, delivered as it is meant
    (mosvideo/deliver.py); from the cache when said before."""
    path = take_path(text, lang, narrator, music)
    if path.exists():
        x, _ = sf.read(path, dtype="float32")
        return np.asarray(x, dtype=np.float32)
    x = deliver.line(text, _sentences(text, lang, voice_for(lang, narrator, music)), RATE)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, x, RATE)
    return x
