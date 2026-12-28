"""Voice-overs for the video maker (ADR-037): which voice a video gets, how a line is read
(rate and pauses by pace, SSML a generative voice takes), the plan's narration checks, and
the cut that puts each shot's voice over the music, lowering the music under it."""

import io
import wave
from typing import Any

import av
import botocore.exceptions
import numpy as np
import pytest

from mos.creative import video_cut, voices
from mos.creative.video_plan import Storyboard, check
from mos.model_gateway.media import MediaRoute, SpeechRequest
from mos.model_gateway.providers import fake_media, polly_speech
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError
from tests.test_video_maker import PLAN, SHORT, real_mp4


def test_a_new_video_gets_a_voice_the_brand_has_not_used_lately() -> None:
    english = [v.id for v in voices.for_language("en-IN")]
    assert english == ["Kajal", "Arjun", "Kiara"]
    assert [v.id for v in voices.for_language("hi-IN")] == ["Kajal", "Arjun", "Kiara"]
    used: list[str] = []
    for _ in range(6):
        used.insert(0, voices.pick("en-IN", used).id)
    # Three videos in a row never share a voice, and the voices take turns.
    assert used[::-1] == ["Kajal", "Arjun", "Kiara", "Kajal", "Arjun", "Kiara"]
    assert voices.pick("en-IN", ["Kajal"], "male").id == "Arjun"
    assert voices.pick("en-IN", ["Arjun"], "male").id == "Arjun"
    with pytest.raises(ValueError, match="no voice"):
        voices.pick("xx-XX", [])


def test_a_line_is_split_into_sentences_and_read_at_the_pace() -> None:
    assert voices.sentences("  Made by hand.  Four hundred hours!  Why? ") == (
        "Made by hand.",
        "Four hundred hours!",
        "Why?",
    )
    assert voices.sentences("हाथ से बना। चार सौ घंटे।") == ("हाथ से बना।", "चार सौ घंटे।")
    assert voices.RATE["slow"] < voices.RATE["comfortable"] < voices.RATE["fast"]
    assert voices.PAUSE_MS["slow"] > voices.PAUSE_MS["fast"]
    with pytest.raises(ValueError, match="rate"):
        SpeechRequest(("Hi.",), "Kajal", "en-IN", rate_percent=150)
    with pytest.raises(ValueError, match="characters"):
        SpeechRequest(("word " * 700,), "Kajal", "en-IN")


def test_polly_gets_ssml_a_generative_voice_takes() -> None:
    request = SpeechRequest(("Made <by> hand.", "Four & more."), "Kajal", "en-IN", 92, 450)
    assert polly_speech.ssml(request) == (
        '<speak><prosody rate="92%">Made &lt;by&gt; hand.</prosody><break time="450ms" />'
        '<prosody rate="92%">Four &amp; more.</prosody></speak>'
    )
    # Billed characters are the words, not the markup.
    assert request.characters == len("Made <by> hand.") + len("Four & more.")


class _Stream:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self, most: int) -> bytes:
        return self.data[:most]

    def close(self) -> None:
        pass


class _Polly:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def synthesize_speech(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(kw)
        if self.error:
            raise botocore.exceptions.ClientError(
                {"Error": {"Code": self.error, "Message": "no"}}, "SynthesizeSpeech"
            )
        return {"AudioStream": _Stream(b"ID3mp3"), "ResponseMetadata": {"RequestId": "r-1"}}


async def test_polly_is_asked_for_a_generative_mp3_and_its_errors_are_sorted() -> None:
    route = MediaRoute("polly", "generative")
    request = SpeechRequest(("Hello there.",), "Arjun", "hi-IN")
    client = _Polly()
    made = await polly_speech.PollySpeechProvider(client).speak(route, request)  # type: ignore[arg-type]
    assert (made.content, made.mime, made.provider_request_id) == (b"ID3mp3", "audio/mpeg", "r-1")
    call = client.calls[0]
    assert {k: call[k] for k in ("Engine", "LanguageCode", "OutputFormat", "TextType")} == {
        "Engine": "generative",
        "LanguageCode": "hi-IN",
        "OutputFormat": "mp3",
        "TextType": "ssml",
    }
    assert call["VoiceId"] == "Arjun"
    with pytest.raises(ProviderUnavailableError):
        await polly_speech.PollySpeechProvider(_Polly("ThrottlingException")).speak(  # type: ignore[arg-type]
            route, request
        )
    with pytest.raises(ProviderRejectedError) as refused:
        await polly_speech.PollySpeechProvider(_Polly("InvalidSsmlException")).speak(  # type: ignore[arg-type]
            route, request
        )
    assert refused.value.kind == "invalid_request"


def _board(**changes: Any) -> Storyboard:
    return Storyboard.model_validate({**PLAN, **changes})


def _codes(board: Storyboard) -> dict[str, str]:
    found = check(board, target_seconds=13, has_logo=True)
    return {f.code: f.severity for f in found}


def test_the_narration_is_checked_before_anything_is_made() -> None:
    hook = {**PLAN["hook"], "voice": "Silence, made by hand."}
    assert "language_not_offered" not in _codes(_board(hook=hook))
    bad = _codes(_board(hook=hook, narration={"language": "xx-XX"}))
    assert bad["language_not_offered"] == "block"
    wrong = _codes(_board(hook=hook, narration={"language": "fr-FR", "voice": "Kajal"}))
    assert wrong["voice_not_offered"] == "block"
    # A word a voice can read two ways is pointed out, not refused.
    tricky = {**PLAN["hook"], "voice": "Read the story."}
    assert _codes(_board(hook=tricky)).get("said_two_ways") == "advice"


def _tone(seconds: float, hz: float, level: float) -> bytes:
    rate = 48_000
    t = np.arange(int(seconds * rate)) / rate
    samples = (level * np.sin(2 * np.pi * hz * t) * 32767).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return out.getvalue()


def _audio(content: bytes) -> Any:
    with av.open(io.BytesIO(content), mode="r") as container:
        frames = [f.to_ndarray() for f in container.decode(container.streams.audio[0])]
    return np.concatenate(frames, axis=1)[0]


def _rms(samples: Any, start: float, end: float) -> float:
    piece = samples[int(start * 48_000) : int(end * 48_000)]
    return float(np.sqrt(np.mean(piece.astype(np.float64) ** 2)))


def _level(samples: Any, start: float, end: float, hz: float) -> float:
    """How loud one frequency is in the window (the music's tone, apart from the voice)."""
    piece = samples[int(start * 48_000) : int(end * 48_000)].astype(np.float64)
    spectrum = np.abs(np.fft.rfft(piece * np.hanning(len(piece))))
    freqs = np.fft.rfftfreq(len(piece), 1 / 48_000)
    return float(spectrum[np.abs(freqs - hz) < 15].max())


async def test_each_shot_speaks_from_its_start_and_the_music_dips_under_the_voice() -> None:
    board = Storyboard.model_validate(SHORT)
    clips = {"hook": real_mp4(5, 30), "scene:1": real_mp4(5, 160)}
    music = _tone(10, 1000, 0.5)
    voice = fake_media.speech_wav(SpeechRequest(("Made by hand.",), "Kajal", "en-IN"))
    plain = _audio((await video_cut.cut(board, "reel", clips, music)).content)
    spoken = _audio(
        (await video_cut.cut(board, "reel", clips, music, voices={"scene:1": voice})).content
    )
    # The scene starts at 2 s; its voice from 2.2 s for about 1.1 s.
    assert abs(_rms(spoken, 0.6, 1.6) - _rms(plain, 0.6, 1.6)) < 0.01
    assert abs(_rms(spoken, 4.0, 5.0) - _rms(plain, 4.0, 5.0)) < 0.01
    # While the voice speaks, the music is at MUSIC_UNDER_VOICE of its level.
    under = _level(spoken, 2.5, 3.0, 1000) / _level(plain, 2.5, 3.0, 1000)
    assert under == pytest.approx(video_cut.MUSIC_UNDER_VOICE, abs=0.05)
    assert _level(spoken, 4.0, 5.0, 1000) / _level(plain, 4.0, 5.0, 1000) == pytest.approx(
        1, abs=0.05
    )


def test_the_music_eases_down_while_a_voice_speaks() -> None:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "v.wav"
        path.write_bytes(_tone(1.0, 300, 0.3))
        job = {"shots": [{"seconds": 2, "voice": None}, {"seconds": 3, "voice": str(path)}]}
        track, speaking, spans = video_cut._voices(job, 5.0)
    rate = 48_000
    assert track.shape == (2, 5 * rate)
    assert speaking[int(1.0 * rate)] == 0.0
    assert speaking[int(2.7 * rate)] == pytest.approx(1.0)
    assert speaking[int(4.5 * rate)] == 0.0
    assert spans == []  # a line nobody asked to caption
    # Not a jump: halfway up at the voice's first sample.
    assert 0.3 < speaking[int(2.2 * rate)] < 0.7
    assert float(np.abs(track[:, : int(2.1 * rate)]).max()) == 0.0


def test_a_spoken_line_is_captioned_in_short_phrases_timed_to_its_voice() -> None:
    assert video_cut.caption_phrases(
        "Every jar is made by hand. In small batches, every week."
    ) == [
        "Every jar is made by hand.",
        "In small batches,",
        "every week.",
    ]
    assert video_cut.caption_phrases("हर जार हाथ से बनता है। छोटे बैच में।") == [
        "हर जार हाथ से बनता है।",
        "छोटे बैच में।",
    ]
    cues = video_cut.caption_cues([(1, 2.2, 3.0, "Made by hand. Every week.")])
    assert [c["text"] for c in cues] == ["Made by hand.", "Every week."]
    # Each phrase lasts its share of the letters, end to end over the voice.
    assert cues[0]["start"] == 2.2
    assert cues[-1]["end"] == pytest.approx(5.2)
    assert cues[0]["end"] == cues[1]["start"]
    assert video_cut.captions_file(cues, "srt").startswith(
        "1\n00:00:02,200 --> 00:00:03,825\nMade by hand.\n\n2\n00:00:03,825 --> 00:00:05,200"
    )
    assert video_cut.captions_file(cues, "vtt").startswith(
        "WEBVTT\n\n00:00:02.200 --> 00:00:03.825\nMade by hand."
    )


async def test_the_cut_burns_in_captions_and_keeps_a_cover_of_its_size() -> None:
    from PIL import Image

    scene = {**SHORT["scenes"][0], "voice": "Made by hand, every week."}
    board = Storyboard.model_validate({**SHORT, "scenes": [scene]})
    clips = {"hook": real_mp4(5, 30), "scene:1": real_mp4(5, 160)}
    line = "Made by hand, every week."
    voice = fake_media.speech_wav(SpeechRequest((line,), "Kajal", "en-IN"))
    said = await video_cut.cut(board, "linkedin", clips, voices={"scene:1": voice})
    assert (said.width, said.height) == (1080, 1350)
    assert [c["text"] for c in said.captions] == video_cut.caption_phrases(line)
    assert said.captions[0]["start"] == pytest.approx(2.2, abs=0.05)
    assert said.cover is not None
    with Image.open(io.BytesIO(said.cover)) as cover:
        assert (cover.format, cover.size) == ("JPEG", (1080, 1350))
    quiet = board.model_copy(update={"cues": board.cues.model_copy(update={"captions": False})})
    plain = await video_cut.cut(quiet, "linkedin", clips, voices={"scene:1": voice})
    assert plain.captions == []
    # The caption is in the picture while the voice speaks, not before.
    assert _frame_at(said.content, 2.6) != _frame_at(plain.content, 2.6)
    assert _frame_at(said.content, 1.0) == _frame_at(plain.content, 1.0)


def _frame_at(content: bytes, seconds: float) -> bytes:
    with av.open(io.BytesIO(content), mode="r") as container:
        stream = container.streams.video[0]
        for frame in container.decode(stream):
            if frame.time is not None and frame.time >= seconds:
                return bytes(frame.to_ndarray(format="rgb24").tobytes())
    raise AssertionError("no frame there")
