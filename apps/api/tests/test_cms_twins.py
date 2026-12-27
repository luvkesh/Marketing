"""The simulated CMS twins (backlog 6.2.1) beyond the conformance kit: lost answers, pages a
person changed in the CMS, a public address that lags, and the demo realm only."""

from dataclasses import replace

import pytest

from mos.connectors.sdk import (
    ApprovedAction,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.connectors.simulated.website import CMS, SimulatedSite
from tests.connector_conformance import approved, demo_account

FIELDS = {"title": "Monsoon offers", "body": "<p>Hill stations</p>"}


def new_page(key: str = "new-1", slug: str = "monsoon-offers", **extra: object) -> ApprovedAction:
    return approved(
        "website.publish_new_page", key=key, kind="post", slug=slug, fields=FIELDS, **extra
    )


@pytest.mark.parametrize("cms", CMS)
async def test_a_site_starts_with_pages_and_answers_at_a_reserved_name(cms: str) -> None:
    twin = SimulatedSite(cms)
    account = demo_account("demo:site")
    info = await twin.site(account)
    assert info.base_url == f"https://demo-site.{cms}.simulated.invalid"
    pages = await twin.pages(account)
    assert pages
    assert pages == await twin.pages(account)
    first = pages[0]
    public = await twin.fetch_public(account, first.path)
    assert public.status_code == 200
    assert public.url == info.base_url + first.path
    assert (await twin.fetch_public(account, "/no-such-page")).status_code == 404
    # Another account is another site.
    assert await twin.read_page(demo_account("other"), first.ref) is None


async def test_a_second_send_of_a_new_page_makes_a_second_page() -> None:
    twin = SimulatedSite("wordpress")
    account = demo_account()
    action = new_page(change_id="change-1")
    first = await twin.execute(account, action)
    second = await twin.execute(account, action)
    assert first.platform_ref != second.platform_ref
    assert second.platform_ref is not None
    page = await twin.read_page(account, second.platform_ref)
    assert page is not None
    assert page.path == "/blog/monsoon-offers-2"
    assert twin.made(account.account_ref, "change-1") == [first.platform_ref, second.platform_ref]
    # find_made answers with the first, which is what a retry must reconcile to.
    found = await twin.find_made(account, action)
    assert found is not None
    assert found.platform_ref == first.platform_ref


async def test_lost_answers_are_found_before_a_retry() -> None:
    twin = SimulatedSite("shopify")
    account = demo_account()
    lost = new_page(simulate="lost_once", change_id="c-lost")
    first = await twin.execute(account, lost)
    assert (first.status, first.platform_ref) == ("unknown", None)
    # Lost before it arrived: nothing to find, so a retry is safe.
    assert await twin.find_made(account, lost) is None
    retried = await twin.execute(account, lost)
    assert retried.status == "succeeded"
    assert twin.sent(account.account_ref, "c-lost") == 2

    unknown = new_page(simulate="unknown", change_id="c-unknown", slug="goa")
    after = await twin.execute(account, unknown)
    assert after.status == "unknown"
    # Made, but the answer was lost: find_made finds it, so no second page is made.
    found = await twin.find_made(account, unknown)
    assert found is not None
    assert found.status == "succeeded"

    with pytest.raises(TransientError):
        await twin.execute(account, new_page(simulate="transient_once", change_id="c-t"))
    with pytest.raises(RateLimitedError):
        await twin.execute(account, new_page(simulate="rate_limited"))
    with pytest.raises(AuthExpiredError):
        await twin.execute(demo_account("a:auth_expired"), new_page())
    refused = await twin.execute(account, new_page(simulate="fail"))
    assert (refused.status, refused.error) == ("failed", "simulated rejection")


async def test_a_page_changed_in_the_cms_refuses_a_stale_draft() -> None:
    twin = SimulatedSite("wordpress")
    account = demo_account()
    page = next(p for p in await twin.pages(account) if p.path == "/about")
    twin.edit_on_site(account.account_ref, "/about", title="About our team")
    stale = approved(
        "website.content_update",
        ref=page.ref,
        base_version=page.version,
        fields={"title": "About us, updated"},
    )
    with pytest.raises(PermanentError, match="changed on the site since it was read"):
        await twin.execute(account, stale)


async def test_a_public_address_that_lags_fails_verification() -> None:
    twin = SimulatedSite("webflow")
    account = demo_account()
    page = next(p for p in await twin.pages(account) if p.kind == "post")
    change = approved(
        "website.content_update",
        ref=page.ref,
        base_version=page.version,
        fields={"title": "Seven monsoon getaways"},
        simulate="stale_public",
    )
    result = await twin.execute(account, change)
    assert result.status == "succeeded"
    verified = await twin.verify_execution(account, change, result)
    assert not verified.verified
    assert "as it was" in verified.detail
    public = await twin.fetch_public(account, page.path)
    assert "Five monsoon getaways" in public.body


async def test_protected_pages_and_kinds_are_refused_by_the_twin() -> None:
    twin = SimulatedSite("wordpress")
    account = demo_account()
    cart = next(p for p in await twin.pages(account) if p.path == "/cart")
    change = approved(
        "website.content_update", ref=cart.ref, base_version=cart.version, fields={"title": "x"}
    )
    with pytest.raises(PermanentError, match="protected on WordPress"):
        await twin.execute(account, change)
    with pytest.raises(PermanentError, match="not changed by API"):
        await twin.execute(
            account,
            approved("website.publish_new_page", kind="theme", slug="dark", fields=FIELDS),
        )
    with pytest.raises(PermanentError, match="protected on WordPress"):
        await twin.execute(
            account,
            approved("website.publish_new_page", kind="page", slug="checkout", fields=FIELDS),
        )
    with pytest.raises(PermanentError, match="slug"):
        await twin.execute(account, new_page(slug="Not A Slug"))
    with pytest.raises(PermanentError, match="cannot change"):
        await twin.execute(
            account,
            approved(
                "website.publish_new_page",
                kind="post",
                slug="x",
                fields={**FIELDS, "script": "<script>"},
            ),
        )


async def test_twins_serve_only_demo() -> None:
    twin = SimulatedSite("shopify")
    live = replace(demo_account(), realm="live")
    assert not (await twin.verify_connection(live)).ok
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.site(live)
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.execute(live, new_page())
    assert not (await twin.verify_connection(demo_account("a:auth_expired"))).ok


async def test_a_fresh_twin_changes_a_page_it_has_not_listed_yet() -> None:
    # Another process (the connector worker) sends a change before reading the site.
    account = demo_account()
    about = next(p for p in await SimulatedSite("wordpress").pages(account) if p.path == "/about")
    fresh = SimulatedSite("wordpress")
    change = approved(
        "website.content_update",
        ref=about.ref,
        base_version=about.version,
        fields={"title": "About our team"},
    )
    result = await fresh.execute(account, change)
    assert result.status == "succeeded"
    assert (await fresh.verify_execution(account, change, result)).verified


def test_published_html_has_a_charset_and_a_phone_viewport() -> None:
    """Bug t2-14: like a real theme, so ₹ and Hindi and phone layouts are what checks see."""
    from mos.connectors.simulated.website import SimulatedSite

    page = SimulatedSite.render({"title": "Goa ₹499", "body": "<p>x</p>"})
    assert page.startswith('<!doctype html><html><head><meta charset="utf-8">')
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
