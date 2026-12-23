"""The demo reviews (growth backlog G.2.1): an account's reviews read like different people
wrote them, and the flags a story is written for are the ones it gets."""

from collections import Counter
from datetime import date, timedelta

import pytest

from mos.community.escalation import escalation
from mos.connectors.simulated.reviews import (
    ENDINGS,
    MAX_WINDOW_DAYS,
    PLACES,
    PLATFORMS,
    STORIES,
    SimulatedReviews,
)
from mos.reputation.service import flags

TWIN = SimulatedReviews(PLATFORMS[0])
END = date(2026, 12, 22)


def reviews(account: str, days: int, end: date = END) -> list[tuple[int, str]]:
    return [
        (r.rating, r.text)
        for d in range(days)
        for r in TWIN.reviews_on(account, end - timedelta(days=d))
    ]


@pytest.mark.parametrize("end", [END, date(2027, 3, 1), date(2027, 5, 15)])
def test_no_review_repeats_in_the_longest_window_a_sync_reads(end: date) -> None:
    for n in range(60):
        texts = Counter(text for _, text in reviews(f"loc-{n}", MAX_WINDOW_DAYS + 1, end))
        assert len(texts) > 40
        assert max(texts.values()) == 1, texts.most_common(1)


def test_the_same_account_and_day_give_the_same_reviews() -> None:
    assert reviews("loc-1", 30) == reviews("loc-1", 30)
    assert reviews("loc-1", 30) != reviews("loc-2", 30)


def test_stories_are_flagged_as_they_are_meant_to_be() -> None:
    names = {kind: places[0] for kind, places in PLACES.items()}
    for rating, stories in STORIES.items():
        texts = [f"{s.format(**names)} {e}".strip() for s in stories for e in ENDINGS[rating]]
        assert len(set(texts)) == len(texts)
        for text in texts:
            assert ("complaint" in flags(rating, text, replied=True)) == (rating <= 2), text
        urgent = sum(escalation(text) is not None for text in texts)
        assert urgent == (len(texts) // 2 if rating == 1 else 0)


def test_about_one_review_in_six_is_a_complaint_and_one_in_twenty_is_urgent() -> None:
    found = [r for n in range(60) for r in reviews(f"loc-{n}", 90)]
    complaints = sum("complaint" in flags(rating, text, True) for rating, text in found)
    urgent = sum(escalation(text) is not None for _, text in found)
    assert 0.14 < complaints / len(found) < 0.20
    assert 0.03 < urgent / len(found) < 0.07
