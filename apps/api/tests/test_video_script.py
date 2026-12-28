"""A script becomes a talking video's plan (mos.creative.video_script, ADR-045)."""

import pytest

from mos.creative import video_script
from mos.creative.video_plan import blocks, check, shots, words

SCRIPTS = [
    "Most people buy pickle that sat on a shelf for a year. Ours is made every Monday, in "
    "small batches, by three aunties in Pune. We use raw mango from one farm, cold-pressed "
    "mustard oil and no vinegar at all. That is why it tastes like home. Order before Friday "
    "and it reaches you by Sunday.",
    "Do you know what makes a good chai? Water first, then tea, then milk. Most cafes skip "
    "the second boil. We never do.",
    "हमारा अचार हर सोमवार बनता है। कच्चा आम, सरसों का तेल और कोई सिरका नहीं। शुक्रवार से पहले "
    "ऑर्डर करें और रविवार तक पाएँ।",
    "Three things to check before you book a hotel in Goa.",
]


@pytest.mark.parametrize("script", SCRIPTS)
def test_every_word_is_said_in_order_and_nothing_blocks(script: str) -> None:
    language = "hi-IN" if "अचार" in script else "en-IN"
    board, seconds = video_script.from_script(script, language=language)
    said = " ".join(s.voice for s in shots(board) if s.voice)
    assert said.split() == script.split()
    # Every shot shows the person talking, and no three cameras in a row are alike.
    made = [s for s in shots(board) if s.visual]
    assert all(s.presenter for s in made)
    cameras = [s.camera for s in made]
    assert all(len(set(cameras[i : i + 3])) > 1 for i in range(len(cameras) - 2))
    found = check(
        board, target_seconds=seconds, tier=None, has_presenter=True, has_product_picture=False
    )
    assert blocks(found) == []
    # The hook's words are on screen from the first frame and are its first words.
    assert script.startswith(board.hook.on_screen)


def test_a_long_sentence_is_cut_before_a_new_clause_not_mid_phrase() -> None:
    board, _ = video_script.from_script(SCRIPTS[0])
    assert board.hook.voice == "Most people buy pickle"
    assert board.scenes[0].voice == "that sat on a shelf for a year."
    assert board.ending.voice == "Order before Friday and it reaches you by Sunday."
    assert board.ending.on_screen == board.ending.voice


def test_a_script_too_long_for_one_video_is_refused() -> None:
    script = " ".join(["We make pickle by hand in Pune every single week of the year."] * 20)
    with pytest.raises(video_script.ScriptTooLongError):
        video_script.from_script(script)
    with pytest.raises(ValueError, match="three words"):
        video_script.from_script("Hello there")


def test_a_title_is_the_first_words() -> None:
    assert video_script.title_of("Do you know what makes a good chai? Water first.") == (
        "Do you know what makes a good…"
    )
    assert video_script.title_of("  Short   one ") == "Short one"
    assert len(words(video_script.title_of(SCRIPTS[0]))) == 7
