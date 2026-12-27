"""Quality-check quotes come from what the person wrote, not the normalised text (B05)."""

from mos.agents.hybrid import excerpt, normal, unapproved_figures

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"


def _quote_first_figure(draft: str) -> str:
    text = normal(draft)
    [(_, start, end)] = unapproved_figures(text, [])
    return excerpt(text, start, end)


def test_quote_keeps_joiners_and_compatibility_characters() -> None:
    draft = f"Save 20% this Diwali {FAMILY} with ﬁne क्\u200dष deals"
    quote = _quote_first_figure(draft)
    assert quote == draft
    assert draft.count(quote) == 1


def test_quote_is_found_again_after_earlier_sentences() -> None:
    draft = f"Hello {FAMILY}. Our \uff21\uff29 team saves 30% on fares! Book now."
    quote = _quote_first_figure(draft)
    assert quote == "Our \uff21\uff29 team saves 30% on fares!"
    assert draft.count(quote) == 1


def test_decomposed_text_quotes_the_original_letters() -> None:
    draft = "Jose\u0301 saves 15% today."
    assert _quote_first_figure(draft) == draft


def test_long_quote_does_not_split_an_emoji_sequence() -> None:
    draft = "a" * 300 + " 40% " + "b" * 194 + FAMILY + " end"
    quote = _quote_first_figure(draft)
    assert len(quote) <= 500
    assert not quote.endswith("\u200d")
    assert quote.endswith("b") or quote.endswith(FAMILY)


def test_plain_text_still_works() -> None:
    assert excerpt("one. two 5% three. four", 9, 11) == "two 5% three."
