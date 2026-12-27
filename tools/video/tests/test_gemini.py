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

from mosvideo import eleven, gemini, sample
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
        assert data["voices"], path.name
        if data.get("by") == "elevenlabs":
            assert set(data["voices"]) <= set(eleven.VOICES), path.name
        words = yaml.safe_load(path.with_name(f"{data.get('words', path.stem)}.yaml").read_text())
        assert all(p["en"] and p["hi"] and p["feel"] and p["tag"] for p in words["parts"]), path.name


def test_elevenlabs_takes_tags_and_an_account_without_the_new_voice_gets_the_older(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert eleven.words(PARTS) == "[curious] Who will do it? [long pause]\n[thrilled] They will!"
    asked: list[str] = []
    refuse = {"code": 403}

    def answer(ask: Any, timeout: int) -> io.BytesIO:
        asked.append(ask.full_url)
        assert ask.get_header("Xi-api-key") == "secret-key" and "secret-key" not in ask.full_url
        if len(asked) == 1:
            raise urllib.error.HTTPError(ask.full_url, refuse["code"], "no", {}, io.BytesIO(b"no"))  # type: ignore[arg-type]
        sound = io.BytesIO()
        sf.write(sound, np.zeros(4410, np.float32), 44_100, format="MP3")
        return io.BytesIO(sound.getvalue())

    monkeypatch.setenv(eleven.KEY, "secret-key")
    monkeypatch.setattr("urllib.request.urlopen", answer)
    _, rate, model = eleven.say(PARTS, "Jade", "hi")
    assert (rate, model) == (44_100, "eleven_v4")
    assert [u.split("/")[-1].split("?")[0] for u in asked] == list(eleven.VOICES["Jade"])
    asked.clear()
    refuse["code"] = 401  # a wrong key, or no credits left: asking again would not help
    with pytest.raises(RuntimeError, match="401"):
        eleven.say(PARTS, "Jade", "hi")


def test_a_sample_without_its_key_is_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(eleven.KEY, raising=False)
    path = Path(__file__).parents[1] / "voice-samples/lesson-2-elevenlabs.yaml"
    assert sample.sample(path, tmp_path / "out") == 0
    assert "skipped" in capsys.readouterr().out


def test_the_music_may_be_a_sample_shorter_than_the_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mosvideo.music.generate", lambda s, mood, seed: np.ones((round(s * RATE) - 1, 2)))
    x = np.sin(np.arange(RATE) / 8).astype(np.float32)
    assert len(sample.over_music(x, "bright", 7)) == int(0.6 * RATE) + RATE + int(1.2 * RATE) - 1
