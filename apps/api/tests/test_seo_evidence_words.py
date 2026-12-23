"""The page numbers an SEO request is given read in plain words (w3 bug 8)."""

from mos.measurement.engine import unavailable
from mos.measurement.pages import WindowValue
from mos.measurement.registry import registry
from mos.website import seo


def _missing(key: str, read: int) -> WindowValue:
    kpi = registry().get(key)
    assert kpi is not None
    return WindowValue(unavailable(kpi, f"Read for {read} of 28 days.", [], {}), read)


def test_a_window_with_days_missing_says_how_many_in_words() -> None:
    assert seo._window_value(_missing("page_clicks", 26), 28) == (
        "Clicks from Google to a page: not enough data yet (2 of these 28 days have no numbers)"
    )
    assert seo._window_value(_missing("landing_key_event_rate", 27), 28) == (
        "Key actions per visit to a landing page: not enough data yet "
        "(1 of these 28 days has no numbers)"
    )


def test_every_page_number_has_a_plain_name() -> None:
    from mos.measurement.pages import PAGE_KPIS

    assert set(seo.PLAIN_NAMES) == set(PAGE_KPIS)
