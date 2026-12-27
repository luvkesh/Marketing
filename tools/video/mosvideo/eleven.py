"""ElevenLabs voices, to be heard next to Google's (mosvideo/gemini.py, `mosvideo voice-sample`).

For comparing only: the free plan has no commercial licence (https://elevenlabs.io/pricing), so
nothing made with it may go into a film.

Docs, read 2026-12-27: https://elevenlabs.io/docs/api-reference/text-to-speech/convert,
https://elevenlabs.io/docs/overview/capabilities/text-to-speech/best-practices (directions are
tags in square brackets before the words, no SSML), https://elevenlabs.io/blog/how-to-add-pauses-in-ai-voiceover
([pause], [long pause]) and
https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices (the
voices' IDs: the older one of each pair stops at the end of 2026, and newer accounts lack it).
"""

from __future__ import annotations

import io
import json
import os
import urllib.error
import urllib.request
from typing import Any

import numpy as np
import soundfile as sf

from mosvideo.gemini import Part

KEY = "ELEVENLABS_VOICE_API_KEY"
HOST = "https://api.elevenlabs.io/v1/text-to-speech"
MODELS = ("eleven_v4", "eleven_v3")
VOICES = {  # the voice, then the older one it takes the place of
    "Jade": ("g7LVvkPWALzPxOQbF6OE", "cgSgspJ2msm6clMCkdW9"),  # a woman, upbeat and natural
    "Lawrence": ("ktkP7Nsj67dw2zcplQYt", "TX3LPaxmHKxFdv7VOQHJ"),  # a man, bright and informative
}
REFUSED = {400, 402, 403, 404, 422}  # another voice or model may still answer; a wrong key or limit not


def words(parts: list[Part]) -> str:
    """The lines with how each is meant before it, and its pause after it."""
    pause = {"short": " [pause]", "long": " [long pause]"}
    return "\n".join((f"[{p.feel}] " if p.feel else "") + p.text + pause.get(p.then, "") for p in parts)


def say(parts: list[Part], voice: str, lang: str) -> tuple[np.ndarray[Any, Any], int, str]:
    """One take of all the parts, its rate, and the model that spoke it."""
    key = os.environ.get(KEY, "")
    if not key:
        raise RuntimeError(f"no {KEY}: add it to the repository's Actions secrets")
    refusals = []
    for model in MODELS:
        for one in VOICES[voice]:
            # A fixed https address: only the voice's ID, one of VOICES, differs.
            ask = urllib.request.Request(  # nosemgrep
                f"{HOST}/{one}?output_format=mp3_44100_128",
                data=json.dumps({"text": words(parts), "model_id": model, "language_code": lang}).encode(),
                headers={"xi-api-key": key, "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(ask, timeout=300) as answer:  # nosemgrep
                    x, rate = sf.read(io.BytesIO(answer.read()), dtype="float32")
                return np.asarray(x if x.ndim == 1 else x.mean(axis=1), np.float32), int(rate), model
            except urllib.error.HTTPError as e:
                refusals.append(f"{model}, {one}: {e.code} {e.read().decode(errors='replace')[:400]}")
                if e.code not in REFUSED:
                    raise RuntimeError(refusals[-1]) from None
    raise RuntimeError("no voice answered:\n" + "\n".join(refusals))
