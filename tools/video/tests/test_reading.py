"""Words on screen come as they are spoken and stay long enough to be read."""

from typing import Any

from mosvideo.motion import Said
from mosvideo.reading import needs, problems, waits

TEXT = "The AI writes the draft. The Brand Guardian checks it before you see it."
LINE = Said(
    1.0,
    5.0,
    TEXT,
    [(m, 0.35 * i) for i, m in enumerate([i for i, c in enumerate(TEXT) if i == 0 or TEXT[i - 1] == " "])],
)


def _scene(**card: Any) -> dict[str, Any]:
    text = {"en": "The Brand Guardian checks it"}
    return {"words": [{"kind": "card", "text": text, "x": 50, "y": 50, "t": 2.75, **card}]}


def test_a_card_that_comes_with_its_words_and_stays_is_fine() -> None:
    assert problems(_scene(), [LINE], 9.0, "en") == []


def test_a_card_that_comes_after_its_words_were_said_is_named() -> None:
    (only,) = problems(_scene(t=4.2), [LINE], 9.0, "en")
    assert "after its words are said" in only


def test_a_card_that_goes_before_it_is_read_is_named() -> None:
    (only,) = problems(_scene(out=3.6), [LINE], 9.0, "en")
    assert "to read" in only
    assert needs("The Brand Guardian checks it") > 1.5


def test_a_shape_may_have_its_own_moment() -> None:
    assert problems(_scene(tall={"t": 4.2}), [LINE], 9.0, "en")


def test_the_voice_waits_for_a_reader_where_it_can() -> None:
    raw = {"words": [{"until": {"line": 1}}, {"until": {"line": 1, "word": {"en": "checks"}}}, {}]}
    text = {"en": "The Brand Guardian checks it"}
    short = {"kind": "card", "text": text, "t": 1.0, "out": 2.0}
    data = {"words": [short, short, {"kind": "card", "text": text, "t": 8.0}]}
    got = waits(raw, data, 2, 9.0, "en")
    assert set(got) == {1, 2}  # before line 1, and before the scene ends
    assert abs(got[1] - (needs(text["en"]) - 1.0)) < 1e-6 and got[1] == got[2]
