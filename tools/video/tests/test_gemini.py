"""The voices that take direction: what is asked, what comes back, and the rests in between."""

from __future__ import annotations

import base64
import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf
import yaml

from mosvideo import gemini, sample
from mosvideo.pace import rests

PARTS = [gemini.Part("Who will do it?", "curious", "long"), gemini.Part("They will!", "thrilled")]
RATE = 24_000


def test_each_model_is_asked_in_the_shape_it_reads() -> None:
    new = gemini.request("gemini-3.8-flash-tts", "Puck", PARTS)
    assert new["contents"][0]["parts"] == [
        {"text": "Who will do it? <long pause>", "speech_metadata": {"style": "curious"}},
        {"text": "They will!", "speech_metadata": {"style": "thrilled"}},
    ]
    assert new["generationConfig"]["speechConfig"] == {"voiceConfig": {"voice": "Puck"}}
    old = gemini.request("gemini-3.1-flash-tts-preview", "Puck", PARTS)
    text = old["contents"][0]["parts"][0]["text"]
    assert text.endswith("#### TRANSCRIPT\n[curious] Who will do it? [long pause]\n\n[thrilled] They will!")


def _answer(data: bytes, kind: str) -> dict[str, Any]:
    part = {"inlineData": {"mimeType": kind, "data": base64.b64encode(data).decode()}}
    return {"candidates": [{"content": {"parts": [part]}}]}


def test_a_wav_and_bare_samples_are_both_heard() -> None:
    x = np.sin(np.arange(2400) / 10).astype(np.float32) * 0.5
    wav = io.BytesIO()
    sf.write(wav, x, RATE, format="WAV", subtype="PCM_16")
    for data, kind in (
        (wav.getvalue(), "audio/wav"),
        ((x * 32767).astype("<i2").tobytes(), "audio/L16;rate=24000"),
    ):
        got, rate = gemini.heard(_answer(data, kind))
        assert rate == RATE and np.allclose(got, x, atol=1e-3)
    with pytest.raises(ValueError, match="no sound"):
        gemini.heard({"candidates": []})


def test_a_refused_model_gives_way_to_the_next_and_the_key_is_never_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def answer(ask: Any, timeout: int) -> io.BytesIO:
        asked.append(ask.full_url)
        assert ask.get_header("X-goog-api-key") == "secret-key" and "secret-key" not in ask.full_url
        if "3.8" in ask.full_url:
            raise urllib.error.HTTPError(ask.full_url, 429, "quota", {}, io.BytesIO(b"quota"))  # type: ignore[arg-type]
        return io.BytesIO(json.dumps(_answer(b"\0\0" * 100, "audio/L16;rate=24000")).encode())

    monkeypatch.setenv(gemini.KEY, "secret-key")
    monkeypatch.setattr("urllib.request.urlopen", answer)
    assert gemini.say(PARTS, "Puck")[2] == "gemini-3.1-flash-tts-preview"
    assert len(asked) == 2
    monkeypatch.delenv(gemini.KEY)
    with pytest.raises(RuntimeError, match="Actions secrets"):
        gemini.say(PARTS, "Puck")


def test_short_rests_between_sentences_are_opened() -> None:
    tone = np.sin(np.arange(RATE) / 8).astype(np.float32) * 0.3
    x = np.concatenate(
        [tone, np.zeros(int(0.35 * RATE), np.float32), tone, np.zeros(int(0.1 * RATE), np.float32), tone]
    )
    found = [b - a for a, b in rests(sample.spaced(x, RATE), RATE)]
    assert found == pytest.approx([0.6, 0.1], abs=0.03)


def test_the_samples_have_words_in_both_languages() -> None:
    for path in sorted((Path(__file__).parents[1] / "voice-samples").glob("*.yaml")):
        data = yaml.safe_load(path.read_text())
        assert data["voices"] and all(p["en"] and p["hi"] and p["feel"] for p in data["parts"]), path.name
