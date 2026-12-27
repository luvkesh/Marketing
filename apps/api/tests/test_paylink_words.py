"""Names on payment links and tracked links keep joiners used by Indic text and emoji."""

import pytest

from mos.paylinks import upi

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"


@pytest.mark.parametrize(
    "name",
    [
        f"दिवाली ट्रेडर्स {FAMILY}",
        f"خصم 20% على AutoGrow {FAMILY}",
        "क्\u200dष",  # Marathi form with ZWJ
        "র\u200d্য",  # Bengali ya-phala with ZWJ
        "ന്\u200c",  # Malayalam with ZWNJ
        "🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",  # Scotland flag
        "❤️ Shop",
    ],
)
def test_names_with_joiners_are_kept(name: str) -> None:
    assert upi.words(name, 120) == name


@pytest.mark.parametrize("bad", ["a\x00b", "a\x07b", "a\u202eb", "a\u2066b"])
def test_control_and_direction_characters_are_refused(bad: str) -> None:
    with pytest.raises(upi.UpiError, match="hidden character"):
        upi.words(bad, 120)


def test_length_and_empty_give_their_own_reason() -> None:
    with pytest.raises(upi.UpiError, match="up to 99 characters"):
        upi.words("a" * 100, 99)
    with pytest.raises(upi.UpiError, match="empty"):
        upi.words("   ", 99)
