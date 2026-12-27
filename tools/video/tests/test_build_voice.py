"""What a film is told in: the course's two voices, or the old ones with real rests."""

from pathlib import Path

import numpy as np
import pytest

from mosvideo import build, spoken, voice
from mosvideo.pace import rests, weight
from mosvideo.script import load

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LESSON = load(SCRIPTS / "academy-meet-your-ai-team.yaml")
RATE = voice.RATE


def _tone(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (0.3 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)


def test_a_hurried_take_gets_a_real_rest_after_each_sentence() -> None:
    text = "It is ten at night. Nobody is awake to answer, except your team. Good."
    said = ["It is ten at night.", "Nobody is awake to answer, except your team.", "Good."]
    x = np.concatenate(
        [y for s in said for y in (_tone(weight(s) / 15), np.zeros(int(0.2 * RATE), np.float32))][:-1]
    )
    got = [b - a for a, b in rests(voice.rested(text, x), RATE)]
    assert got == pytest.approx([voice.REST, voice.REST], abs=0.04)


def test_a_take_that_rests_enough_is_left_alone() -> None:
    x = np.concatenate([_tone(1.0), np.zeros(int(0.8 * RATE), np.float32), _tone(1.0)])
    assert np.array_equal(voice.rested("One of these. And one of those.", x), x)


def test_a_film_keeps_its_voice_until_the_new_ones_are_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "READY", False)
    before = build.fingerprint(LESSON, None)
    monkeypatch.setattr(spoken, "feelings", lambda _: {"title": "sad"})
    assert build.fingerprint(LESSON, None) == before and not spoken.told(LESSON.id)
    monkeypatch.setattr(spoken, "READY", True)
    assert build.fingerprint(LESSON, None) != before and spoken.told(LESSON.id)
    assert not spoken.told("no-such-film")


def test_a_film_with_directions_waits_for_its_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "READY", True)
    monkeypatch.setattr(spoken, "takes", lambda *_: None)
    monkeypatch.setattr(build, "polly_ready", lambda: True)
    with pytest.raises(RuntimeError, match="mosvideo speak academy-meet-your-ai-team"):
        build._said(LESSON, "en")


def test_a_film_with_directions_is_told_by_the_courses_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "READY", True)
    lines = {s.id: [_tone(1.0) for _ in s.say] for s in LESSON.scenes()}
    monkeypatch.setattr(
        spoken, "takes", lambda *_: spoken.Takes(_tone(2.0), lines, ['hook line 0: heard "no" for "yes"'])
    )
    got = build._said(LESSON, "hi")
    assert got.lines is lines and len(got.title_audio) == 2 * RATE and len(got.misheard) == 1
    plan = build._planned(LESSON, "hi", got, None)
    assert len(plan.scenes) == len(list(LESSON.scenes()))


def test_a_new_direction_draws_the_film_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoken, "READY", True)
    before = build.fingerprint(LESSON, None)
    assert before == build.fingerprint(LESSON, None)
    monkeypatch.setattr(spoken, "feelings", lambda _: {"title": "sad"})
    assert build.fingerprint(LESSON, None) != before
