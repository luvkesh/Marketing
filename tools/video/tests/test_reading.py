"""Words on screen come as they are spoken and stay long enough to be read."""

from typing import Any

from mosvideo.motion import Said
from mosvideo.reading import needs, problems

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
