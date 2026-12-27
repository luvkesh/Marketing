"""Where a tracked link sends a visitor: our UTM values, the business's own kept (t2-3, t2-12)."""

from uuid import UUID

from mos.paylinks import links
from mos.paylinks.models import TrackedLink

CAMPAIGN = UUID("01a2a840-0286-7518-8000-000000000001")


def dest(url: str, campaign: UUID | None = None) -> str:
    return links.tagged(
        TrackedLink(url=url, placement="instagram", code="NWGQ575P", campaign_id=campaign)
    )


def test_keeps_the_business_utm_values_we_do_not_write() -> None:
    got = dest("https://example.com/offer?utm_campaign=diwali&utm_term=goa&ref=ig#book")
    assert got == (
        "https://example.com/offer?utm_campaign=diwali&utm_term=goa&ref=ig"
        "&utm_source=instagram&utm_medium=link&utm_content=NWGQ575P#book"
    )


def test_our_campaign_replaces_theirs_only_when_a_campaign_is_chosen() -> None:
    got = dest("https://example.com/?utm_campaign=diwali&utm_source=old&utm_term=goa", CAMPAIGN)
    assert got == (
        "https://example.com/?utm_term=goa&utm_source=instagram&utm_medium=link"
        f"&utm_campaign=mos-{CAMPAIGN}&utm_content=NWGQ575P"
    )


def test_keeps_the_rest_of_the_query_exactly_as_written() -> None:
    got = dest("https://example.com/s?q=a%20b&next=%2Fx%3Fy%3D1&flag&raw=%E9")
    assert got == (
        "https://example.com/s?q=a%20b&next=%2Fx%3Fy%3D1&flag&raw=%E9"
        "&utm_source=instagram&utm_medium=link&utm_content=NWGQ575P"
    )
    assert dest("https://example.com/") == (
        "https://example.com/?utm_source=instagram&utm_medium=link&utm_content=NWGQ575P"
    )
    # An encoded key we write is still ours to replace.
    assert dest("https://example.com/?utm%5Fsource=old").startswith(
        "https://example.com/?utm_source=instagram&"
    )
