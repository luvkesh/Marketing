"""The films' two voices: who speaks, what is asked, and how a take is cut into its lines."""

from __future__ import annotations

import io
import json
import urllib.error
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from mosvideo import gemini, spoken
from mosvideo.script import load

RATE = spoken.RATE
SCRIPTS = Path(__file__).parents[1] / "scripts"
LESSON = load(SCRIPTS / "academy-meet-your-ai-team.yaml")


def _tone(seconds: float) -> np.ndarray[Any, Any]:
    return (np.sin(np.arange(int(seconds * RATE)) / 8) * 0.3).astype(np.float32)


def _take(*lengths: float) -> np.ndarray[Any, Any]:
    """Speech and rest by turns, in seconds."""
    parts = [_tone(s) if i % 2 == 0 else np.zeros(int(s * RATE), np.float32) for i, s in enumerate(lengths)]
    return np.concatenate(parts)


def test_the_two_voices_take_turns_by_chapter() -> None:
    who = {p.stem: spoken.voice_of(load(p)) for p in sorted(SCRIPTS.glob("*.yaml"))}
    assert who["academy-director-mindset"] == who["academy-meet-your-ai-team"] == spoken.WOMAN
    assert who["academy-ask-for-an-answer"] == who["academy-brief-with-context"] == spoken.MAN
    assert who["academy-outcomes-that-matter"] == spoken.WOMAN
    women = sum(v == spoken.WOMAN for v in who.values())
    assert abs(2 * women - len(who)) <= len(who) // 5


def test_every_line_is_asked_for_once_with_a_direction_and_no_mark() -> None:
    for lang in ("en", "hi"):
        found = spoken.passages(LESSON, lang)
        lines = [s for p in found for s in p.lines]
        assert lines[0].scene == "title"
        assert len(lines) == 1 + sum(len(s.say) for s in LESSON.scenes())
        for p in found:
            assert sum(len(s.text) for s in p.lines) <= spoken.PASSAGE or len({s.scene for s in p.lines}) == 1
            parts = p.parts()
            assert all(part.feel for part in parts)
            assert not any(part.then for part in parts)  # a pause mark is read aloud
            assert not any("](/" in part.text for part in parts)


def test_a_new_direction_asks_again_for_its_passage_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "feelings", lambda _: {})
    before = [p.key for p in spoken.passages(LESSON, "en")]
    last = list(LESSON.scenes())[-1]
    monkeypatch.setattr(spoken, "feelings", lambda _: {last.id: ["proud"] * len(last.say)})
    after = [p.key for p in spoken.passages(LESSON, "en")]
    assert before[:-1] == after[:-1] and before[-1] != after[-1]
    monkeypatch.setattr(spoken, "feelings", lambda _: {"again": {last.id: 1}})
    assert [p.key for p in spoken.passages(LESSON, "en")][-1] not in {before[-1], after[-1]}


def test_a_direction_for_a_line_that_is_not_there_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    first = next(iter(LESSON.scenes()))
    monkeypatch.setattr(
        spoken,
        "feelings",
        lambda _: {"nowhere": ["x"], first.id: ["x"] * (len(first.say) + 1), "again": {"no": 1}},
    )
    assert len(spoken.problems(LESSON)) == 3


def test_every_direction_belongs_to_a_line() -> None:
    names = {p.stem for p in SCRIPTS.glob("*.yaml")}
    for path in spoken.FEEL.glob("*.yaml"):
        assert path.stem in names, path.name
        assert spoken.problems(load(SCRIPTS / path.name)) == []


def test_a_take_is_cut_at_the_rests_its_lines_end_at() -> None:
    # Two lines: the first has two sentences and a comma's rest, the second one sentence.
    texts = ["Who is going to do it all? They will, all nine of them.", "Here they are, your whole new team."]
    x = _take(1.5, 0.5, 0.5, 0.15, 0.9, 1.0, 2.0)
    cuts = spoken.cut(texts, x, RATE)
    assert cuts is not None
    assert cuts[0] == pytest.approx((0.0, 3.55), abs=0.03)
    assert cuts[1] == pytest.approx((4.55, 6.55), abs=0.03)
    assert spoken.cut([*texts, "And more.", "And more.", "And more."], _take(3.0), RATE) is None


def test_a_rest_inside_a_line_is_not_taken_for_its_end(monkeypatch: pytest.MonkeyPatch) -> None:
    # The rests of the first take of 28 Dec 2026: "And it is wrong." was cut off its line and
    # said with the next one, for the voice rests as long before it as after it.
    texts = [
        "The airline's chatbot is happy to help. Buy your ticket now, it says. Claim the discount within ninety days.",
        "It sounds so sure. And it is wrong.",
        "The customer asks for the money back. And the airline has an answer. The chatbot is responsible!",
    ]
    heard = [(1.11, 1.37), (1.64, 1.94), (2.58, 3.6), (4.45, 4.65), (5.12, 5.87), (6.84, 7.11), (8.16, 9.1)]
    heard += [(10.24, 11.31), (11.63, 11.82), (11.96, 12.16), (12.72, 13.5), (15.03, 15.79), (16.59, 16.85)]
    heard += [(17.45, 18.17), (18.47, 18.59), (18.84, 18.96), (20.08, 20.17)]
    monkeypatch.setattr(spoken, "rests", lambda x, rate: heard)
    cuts = spoken.cut(texts, np.zeros(int(21.12 * RATE), np.float32), RATE)
    assert cuts == [(0.0, 8.16), (9.1, 12.72), (13.5, 21.12)]


def test_a_cut_a_word_too_late_is_moved_to_where_both_lines_are_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 28 Dec 2026: "How many?" was said with "In every direction!", the line before it.
    lines = ("And off they go. In every direction!", "How many? By when? For whom?", "Now with direction.")
    said = [(0.0, 1.0, "And off they go."), (1.6, 2.6, "In every direction!"), (3.2, 3.7, "How many?")]
    said += [(4.3, 4.8, "By when?"), (5.4, 6.0, "For whom?"), (7.0, 8.0, "Now with direction.")]
    x = np.arange(int(8.2 * RATE), dtype=np.float32) / RATE  # a take whose samples are their own time
    monkeypatch.setattr(spoken, "rests", lambda x, rate: [(a[1], b[0]) for a, b in pairwise(said)])

    def hear(piece: np.ndarray[Any, Any], rate: int, lang: str = "en") -> str:
        return " ".join(text for a, b, text in said if piece[0] <= a + 0.05 and piece[-1] >= b - 0.05)

    monkeypatch.setattr(spoken.hear, "transcribe", hear)
    p = spoken.Passage(
        "a-film", "en", "Sulafat", tuple(spoken.Said("s", i, t, ("",)) for i, t in enumerate(lines))
    )
    wrongly = [(0.0, 3.7), (4.3, 6.0), (7.0, 8.0)]
    cuts, heard = spoken.mended(p, x, wrongly, [hear(q, RATE) for q in spoken.pieces(x, wrongly)])
    assert cuts == [(0.0, 2.6), (3.2, 6.0), (7.0, 8.0)] and heard == list(lines)


def test_a_line_rests_between_its_sentences_and_is_never_too_soft() -> None:
    x = _take(1.0, 0.4, 1.0, 0.2, 1.0, 2.0, 1.0)
    y = spoken.finished(x, spoken._speaks(x))
    found = [b - a for a, b in spoken.rests(y, RATE)]
    assert found == pytest.approx([spoken.LEAST, 0.2, spoken.MOST], abs=0.03)
    soft = spoken.finished(x * 0.2, spoken._speaks(x))
    assert 20 * np.log10(spoken._speaks(soft) / spoken._speaks(x)) == pytest.approx(
        spoken.SOFTEST_DB, abs=0.2
    )


def test_hindi_is_compared_by_its_letters() -> None:
    assert spoken.alike("हाँ, यह बड़ा है।", "हां यह बडा है") == 1.0
    assert spoken.alike("आप, और आपकी मार्केटर प्रिया।", "कल बारिश होगी") < spoken.HEARD


def test_hindi_is_compared_by_its_sounds_across_two_alphabets() -> None:
    # What Whisper wrote down of the voice's first Hindi, on 27 Dec 2026.
    said = "अब, सनराइज़ हॉलिडेज़, पुणे की आपकी ट्रैवल एजेंसी। पूरी कंपनी में बस दो लोग।"
    assert spoken.alike(said, "अब, Sunrise Holidays, पूने की आपकी Travel Agency. पूरी कंपनी में बस दो लोग.") > 0.9
    assert spoken.alike("ये रहे वे। ए आई कंट्रोल्स में ए आई टीम खोलिए।", said) < spoken.HEARD


def test_every_line_is_heard_by_itself_in_its_language(monkeypatch: pytest.MonkeyPatch) -> None:
    # Given two pieces at once, a language model wrote "Now the marketing director is you" for a
    # piece that says "Now" and nothing else: the wrong cut passed (28 Dec 2026).
    monkeypatch.setattr(spoken.hear, "transcribe", lambda x, rate, lang="en": f"{lang} {len(x) / rate:.0f} s")
    assert spoken._heard("hi", [_tone(1.0), _tone(2.0)]) == ["hi 1 s", "hi 2 s"]
    assert spoken._heard("en", [_tone(1.0)]) == ["en 1 s"]


def test_the_hindi_listener_is_fetched_in_the_form_it_is_loaded_in() -> None:
    # The int8 files mishear on processors without VNNI: the script keeps unsigned ones.
    fetch = (Path(spoken.HERE) / "get-models.sh").read_text()
    assert '"$dir/whisper-turbo/turbo-$part.uint8.onnx"' in fetch
    assert "encoder.uint8.onnx" in (Path(spoken.HERE) / "mosvideo/hear.py").read_text()


def test_a_pause_mark_read_aloud_is_wrong() -> None:
    p = spoken.passages(LESSON, "en")[0]
    fine = [said.text for said in p.lines]
    assert spoken.wrong(p, fine) == []
    assert "read aloud" in spoken.wrong(p, [fine[0] + " Long pause.", *fine[1:]])[0]
    hi = spoken.passages(LESSON, "hi")[0]
    fine = [said.text for said in hi.lines]
    assert "read aloud" in spoken.wrong(hi, [fine[0] + " लॉन्ग पॉज़।", *fine[1:]])[0]


def _refusal(code: int, text: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "no", {}, io.BytesIO(text.encode()))  # type: ignore[arg-type]


def test_a_busy_minute_is_waited_out_and_a_spent_day_is_not() -> None:
    naps: list[float] = []
    answers: list[Any] = [_refusal(429, '{"retryDelay": "7s"}'), _refusal(503, "busy")]
    answers += [ConnectionResetError("cut off"), {"ok": 1}]

    def ask() -> dict[str, Any]:
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return dict(a)

    assert spoken.patient(ask, naps.append) == {"ok": 1}
    assert naps[0] == 8 and len(naps) == 3
    answers[:] = [_refusal(429, '{"quotaId": "RequestsPerDayPerProject", "quotaValue": "100"}')]
    with pytest.raises(spoken.Spent, match="100"):
        spoken.patient(ask, naps.append)
    answers[:] = [_refusal(400, "bad")]
    with pytest.raises(RuntimeError, match="400 bad"):
        spoken.patient(ask, naps.append)


def test_a_film_is_spoken_kept_and_read_back(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(spoken, "KEPT", tmp_path)
    asked: list[dict[str, Any]] = []

    def post(model: str, body: dict[str, Any]) -> dict[str, Any]:
        asked.append(body)
        parts = body["contents"][0]["parts"]
        x = [np.zeros(1200, np.float32)]
        loud = 1.0 if len(asked) % 2 else 0.5  # passages come louder and softer
        for p in parts:
            words = p["text"].split(" <")[0]
            rest = 1.2 if "<long" in p["text"] else 0.5 if "<short" in p["text"] else 0.2
            x += [_tone(spoken.weight(words) / 15), np.zeros(int(rest * RATE), np.float32)]
        sound = (np.concatenate(x) * loud * 32767).astype("<i2").tobytes()
        inline = {"mimeType": "audio/L16;rate=24000", "data": __import__("base64").b64encode(sound).decode()}
        return {
            "candidates": [{"content": {"parts": [{"inlineData": inline}]}}],
            "usageMetadata": {"candidatesTokenCount": 10},
        }

    monkeypatch.setattr(gemini, "post", post)
    monkeypatch.setattr(spoken.hear, "transcribe", lambda x, rate, lang="en": "")
    monkeypatch.setattr(spoken, "wrong", lambda p, heard: [])
    assert spoken.takes(LESSON, "en") is None
    assert spoken.speak([LESSON], ["en"]) == 0
    assert len(asked) == len(spoken.passages(LESSON, "en"))
    assert spoken.speak([LESSON], ["en"]) == 0 and len(asked) == len(spoken.passages(LESSON, "en"))
    got = spoken.takes(LESSON, "en")
    assert got is not None
    assert {k: len(v) for k, v in got.lines.items()} == {s.id: len(s.say) for s in LESSON.scenes()}
    for scene in LESSON.scenes():
        for line, x in zip(scene.say, got.lines[scene.id], strict=True):
            speech = len(x) / RATE - sum(b - a for a, b in spoken.rests(x, RATE))
            assert speech == pytest.approx(spoken.weight(line.texts()["en"]) / 15, rel=0.25)
            assert spoken._speaks(x) == pytest.approx(spoken.LEVEL, rel=0.05)
    note = json.loads(next(tmp_path.rglob("*.json")).read_text())
    assert note["takes"] == 1 and note["tokens"] == 10

    # A take cut the way it was before is cut and heard again, and the voice is asked for nothing.
    file = next(tmp_path.rglob("*.json"))
    file.write_text(json.dumps({**note, "cut": 1, "cuts": [], "wrong": ["a line"]}))
    before = len(asked)
    assert spoken.speak([LESSON], ["en"]) == 0 and len(asked) == before
    assert json.loads(file.read_text()) == note


def test_a_take_nobody_could_listen_to_is_kept_and_heard_the_next_time(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(spoken, "KEPT", tmp_path)
    p = spoken.passages(LESSON, "hi")[0]
    asked: list[str] = []

    def request(ask: Any) -> dict[str, Any]:
        asked.append("a take")
        return {}

    monkeypatch.setattr(spoken, "patient", request)
    monkeypatch.setattr(gemini, "heard", lambda answer: (_tone(3.0), RATE))

    def silent(p: spoken.Passage, x: np.ndarray[Any, Any]) -> dict[str, Any]:
        raise RuntimeError("no answer after ten tries")

    monkeypatch.setattr(spoken, "listened", silent)
    with pytest.raises(RuntimeError):
        spoken.ask(p)
    assert p in list(spoken.missing([LESSON], ["hi"])) and p.file.exists()
    monkeypatch.setattr(spoken, "listened", lambda p, x: {"wrong": [], "cut": spoken.VERSION})
    assert spoken.ask(p)["wrong"] == [] and asked == ["a take"]
    assert p not in list(spoken.missing([LESSON], ["hi"]))


def test_only_a_film_with_directions_is_spoken() -> None:
    assert spoken.directed(LESSON.id)
    assert not spoken.directed("no-such-film")


def test_the_best_take_is_kept_when_the_days_requests_run_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(spoken, "KEPT", tmp_path)
    p = spoken.passages(LESSON, "hi")[0]
    asked: list[str] = []

    def one_left(ask: Any) -> dict[str, Any]:
        asked.append("a take")
        if len(asked) > 1:
            raise spoken.Spent("today's 10 requests are used up")
        return {}

    monkeypatch.setattr(spoken, "patient", one_left)
    monkeypatch.setattr(gemini, "heard", lambda answer: (_tone(3.0), RATE))
    monkeypatch.setattr(spoken, "listened", lambda p, x: {"wrong": ["hook line 0"], "cut": spoken.VERSION})
    note = spoken.ask(p)
    assert note["wrong"] == ["hook line 0"] and note["takes"] == 1 and len(asked) == 2
    assert json.loads(p.note.read_text(encoding="utf-8")) == note
