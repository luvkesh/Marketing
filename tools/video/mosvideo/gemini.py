"""Google's Gemini voices, which take direction: each part of a take says how it is meant.

Owner, 2026-12-27, of the voice of "They will!": "should be exciting but it sounds very dull",
and of the free voice with its melody lifted: "still not good". Kokoro (mosvideo/voice.py)
cannot be told how to say a line. This is for hearing whether these voices can, before any
film changes: no film uses it yet (`mosvideo voice-sample`).

Docs, read 2026-12-27: https://ai.google.dev/gemini-api/docs/generate-content/speech-generation
(3.8: the words in `text`, the delivery in `speech_metadata.style`; its <long pause> is not
used: heard 2026-12-27, the voice said "Long pause" aloud after four lines of eleven, and without
the marks it rests 0.6 to 1.3 s after a line by itself),
https://ai.google.dev/gemini-api/docs/rate-limits (limits are per project). The 3.1 and 2.5
previews have no `speech_metadata`: they read the direction before the transcript, and tags in
square brackets. The key is GEMINI_VOICE_API_KEY, a name of its own because the app's
GEMINI_API_KEY switches on other things.
"""

from __future__ import annotations

import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

import numpy as np
import soundfile as sf

KEY = "GEMINI_VOICE_API_KEY"
HOST = "https://generativelanguage.googleapis.com/v1beta/models"
# The best first; the previews have a free tier, and are asked when the first is refused.
MODELS = ("gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts")
PERSONA = (
    "A warm, lively presenter telling a friend a good story. Real feeling, a smile in the voice, "
    "clear words, never an announcer. Leave a clear pause after every sentence."
)
REFUSED = {400, 403, 404, 429}  # another model may still answer


@dataclass(frozen=True)
class Part:
    """Some words, how they are meant, and the pause after them ("short", "long" or none), for
    the voices that take a mark for it."""

    text: str
    feel: str = ""
    then: str = ""


def request(model: str, voice: str, parts: list[Part]) -> dict[str, Any]:
    """What the model is asked, in the shape it reads."""
    if model.startswith("gemini-3.8"):
        said: list[dict[str, Any]] = []
        for p in parts:
            part: dict[str, Any] = {"text": p.text}
            if p.feel:
                part["speech_metadata"] = {"style": p.feel}
            said.append(part)
        config: dict[str, Any] = {"voiceConfig": {"voice": voice}}
    else:
        tagged = "2.5" not in model  # the older one reads a tag aloud
        words = "\n\n".join(
            (f"[{p.feel}] " if p.feel and tagged else "")
            + p.text
            + (f" [{p.then} pause]" if p.then and tagged else "")
            for p in parts
        )
        said = [{"text": f"### DIRECTOR'S NOTES\n{PERSONA}\n\n#### TRANSCRIPT\n{words}"}]
        config = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
    return {
        "contents": [{"role": "user", "parts": said}],
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": config},
    }


def heard(answer: dict[str, Any]) -> tuple[np.ndarray[Any, Any], int]:
    """The sound in an answer, as mono floats, and its rate: a WAV, or bare 16-bit samples."""
    found = [
        p["inlineData"]
        for c in answer.get("candidates", [])
        for p in c.get("content", {}).get("parts", [])
        if "inlineData" in p
    ]
    if not found:
        raise ValueError(f"no sound in the answer: {json.dumps(answer)[:300]}")
    data = b"".join(base64.b64decode(f["data"]) for f in found)
    if data[:4] == b"RIFF":
        x, rate = sf.read(io.BytesIO(data), dtype="float32")
        return np.asarray(x if x.ndim == 1 else x.mean(axis=1), np.float32), int(rate)
    kind = found[0].get("mimeType", "")
    rate = int(kind.split("rate=")[1].split(";")[0]) if "rate=" in kind else 24_000
    return np.frombuffer(data[: len(data) // 2 * 2], "<i2").astype(np.float32) / 32768, rate


def post(model: str, body: dict[str, Any]) -> dict[str, Any]:
    """One question to a model, and its answer; an HTTPError when it is refused."""
    key = os.environ.get(KEY, "")
    if not key:
        raise RuntimeError(f"no {KEY}: add it to the repository's Actions secrets")
    # A fixed https address: only the model's name, one of this package's own, differs.
    ask = urllib.request.Request(  # nosemgrep
        f"{HOST}/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(ask, timeout=300) as answer:  # nosemgrep
        out: dict[str, Any] = json.load(answer)
    return out


def say(
    parts: list[Part], voice: str, models: tuple[str, ...] = MODELS
) -> tuple[np.ndarray[Any, Any], int, str]:
    """One take of all the parts, its rate, and the model that spoke it."""
    refusals = []
    for model in models:
        for wait in (20, 40, None):
            try:
                x, rate = heard(post(model, request(model, voice, parts)))
                return x, rate, model
            except urllib.error.HTTPError as e:
                why = e.read().decode(errors="replace")[:400]
                if e.code < 500 or wait is None:
                    refusals.append(f"{model}: {e.code} {why}")
                    if e.code not in REFUSED and e.code < 500:
                        raise RuntimeError(refusals[-1]) from None
                    break
                time.sleep(wait)
    raise RuntimeError("no model answered:\n" + "\n".join(refusals))
