"""A brand's sites and their protected zones over the API (backlog 6.1.1): a CMS site takes
its address from the CMS, an assisted one is HTTPS and unverified, zones the brand adds
need governance and a recent second factor, and the defaults cannot be removed."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.website.models import Site
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def stepped_up(t: Team, method: str, path: str, body: Any = None) -> Response:
    """The owner, signed in just now with a second factor."""
    return await t.client.request(
        method, f"{t.base}{path}", json=body, headers=auth(t.subs["owner"], mfa=True)
    )


async def wordpress_site(t: Team, ref: str = "demo-wp") -> dict[str, Any]:
    account = await connect(t, "simulated_wordpress", ref)
    body = {"name": "Main site", "integration_account_id": account["id"]}
    return await t.made("owner", "POST", "/sites", body)


async def protection(t: Team, site: dict[str, Any], path: str, kind: str = "page") -> Any:
    r = await t.client.get(
        f"{t.base}/sites/{site['id']}/protection",
        params={"path": path, "kind": kind},
        headers=auth(t.subs["viewer"]),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def audit_actions(t: Team, test_db: DbHandles) -> list[str]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.action.like("website.%"))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


async def test_a_cms_site_takes_its_address_from_the_cms(t: Team, test_db: DbHandles) -> None:
    site = await wordpress_site(t)
    assert site["mode"] == "cms"
    assert site["base_url"] == "https://demo-wp.wordpress.simulated.invalid"
    assert site["domain"] == "demo-wp.wordpress.simulated.invalid"
    assert site["domain_verified_at"] is not None
    assert site["platform"] == "simulated_wordpress"
    assert site["data_realm"] == "demo"
    assert site["cms"]["name"] == "WordPress"
    assert site["cms"]["paths"] == {"page": "/{slug}", "post": "/blog/{slug}"}
    sources = [z["source"] for z in site["zones"]]
    # Defaults first, then the CMS's own; nothing the brand added yet, nothing removable.
    assert sources == sorted(sources, key=["default", "platform", "brand"].index)
    assert {"default", "platform"} == set(sources)
    assert all(z["id"] is None for z in site["zones"])

    listed = await t.call("viewer", "GET", "/sites")
    assert [s["id"] for s in listed.json()] == [site["id"]]
    # The same account or domain cannot back a second active site.
    again = await t.call(
        "owner",
        "POST",
        "/sites",
        {"name": "Again", "integration_account_id": site["integration_account_id"]},
    )
    assert problem(again) == (409, "site_exists")

    pages = await t.call("viewer", "GET", f"/sites/{site['id']}/pages")
    assert pages.status_code == 200, pages.text
    by_path = {p["path"]: p for p in pages.json()}
    assert by_path["/about"]["protected"] is False
    assert by_path["/about"]["url"] == f"{site['base_url']}/about"
    assert by_path["/cart"]["zone"]["pattern"] == "**/cart/**"
    assert by_path["/my-account"]["zone"]["source"] == "default"
    assert by_path["/refund-policy"]["zone"]["pattern"] == "**/refund-policy"
    assert site["cms"]["fields"] == ["title", "body", "excerpt", "meta_title", "meta_description"]
    # One page with its text, for drafting; a protected one says which zone.
    about = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/pages/{by_path['/about']['ref']}", None
    )
    assert about["fields"]["title"] == "About us"
    assert about["fields"]["body"].startswith("<h1>About us</h1>")
    assert about["protected"] is False
    cart = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/pages/{by_path['/cart']['ref']}", None
    )
    assert cart["zone"]["pattern"] == "**/cart/**"
    missing = await t.call("viewer", "GET", f"/sites/{site['id']}/pages/no-such-page")
    assert problem(missing) == (404, "page_not_found")

    checked = await protection(t, site, "/en-in/Checkout/pay")
    assert checked["path"] == "/en-in/checkout/pay"
    assert checked["protected"] is True
    assert checked["zone"]["source"] == "default"
    assert (await protection(t, site, "/blog/cart-tips"))["protected"] is False
    plugin = await protection(t, site, "/x", kind="plugin")
    assert plugin["zone"]["source"] == "platform"
    assert "WordPress" in plugin["zone"]["reason"]
    bad = await t.client.get(
        f"{t.base}/sites/{site['id']}/protection",
        params={"path": "/a/../../etc"},
        headers=auth(t.subs["viewer"]),
    )
    assert problem(bad) == (422, "invalid_path")

    # Archived, the domain is free for another site.
    archived = await t.made("owner", "POST", f"/sites/{site['id']}/archive", None)
    assert archived["status"] == "archived"
    assert archived["archived_at"] is not None
    assert (await wordpress_site(t))["status"] == "active"
    assert await audit_actions(t, test_db) == [
        "website.site_added",
        "website.site_archived",
        "website.site_added",
    ]


async def test_an_assisted_site_is_https_and_unverified(t: Team) -> None:
    http = await t.call("owner", "POST", "/sites", {"name": "Blog", "base_url": "http://x.com"})
    assert problem(http) == (422, "https_required")
    neither = await t.call("owner", "POST", "/sites", {"name": "Blog"})
    assert problem(neither) == (422, "validation_failed")
    ip = await t.call("owner", "POST", "/sites", {"name": "Blog", "base_url": "10.0.0.1"})
    assert problem(ip)[0] == 422

    site = await t.made(
        "owner", "POST", "/sites", {"name": "Blog", "base_url": "https://www.Example.com/about"}
    )
    assert site["mode"] == "assisted"
    assert site["base_url"] == "https://www.example.com"
    assert site["domain"] == "example.com"
    assert site["domain_verified_at"] is None
    assert site["cms"] is None
    assert site["data_realm"] == "live"
    assert {z["source"] for z in site["zones"]} == {"default"}
    same = await t.call("owner", "POST", "/sites", {"name": "Blog", "base_url": "example.com"})
    assert problem(same) == (409, "site_exists")
    pages = await t.call("viewer", "GET", f"/sites/{site['id']}/pages")
    assert problem(pages) == (409, "assisted_site")

    social = await connect(t, "simulated_instagram", "demo-ig")
    not_cms = await t.call(
        "owner", "POST", "/sites", {"name": "IG", "integration_account_id": social["id"]}
    )
    assert problem(not_cms) == (422, "not_a_cms")
    # Marketers run content, not the brand's integrations.
    marketer = await t.call("marketer", "POST", "/sites", {"name": "B", "base_url": "b.com"})
    assert marketer.status_code == 403


async def test_brand_zones_need_governance_and_a_recent_sign_in(
    t: Team, test_db: DbHandles
) -> None:
    site = await t.made("owner", "POST", "/sites", {"name": "Shop", "base_url": "shop.example"})
    zones = f"/sites/{site['id']}/zones"
    body = {"kind": "path", "pattern": "/Offers/**", "reason": "Offers are set by pricing."}
    assert (await t.call("marketer", "POST", zones, body)).status_code == 403
    assert (await t.call("approver", "POST", zones, body)).status_code == 403
    # Without a recent second factor the zone is refused and nothing is kept.
    assert problem(await t.call("owner", "POST", zones, body))[0] == 401
    assert (await protection(t, site, "/offers/diwali"))["protected"] is False

    made = await stepped_up(t, "POST", zones, body)
    assert made.status_code == 201, made.text
    zone = made.json()
    assert (zone["pattern"], zone["source"]) == ("/offers/**", "brand")
    checked = await protection(t, site, "/offers/diwali")
    assert checked["zone"]["id"] is None  # the check names the zone, not its row
    assert checked["zone"]["reason"] == "Offers are set by pricing."
    assert problem(await stepped_up(t, "POST", zones, body)) == (409, "zone_exists")
    default = {"kind": "path", "pattern": "**/cart/**", "reason": "again"}
    assert problem(await stepped_up(t, "POST", zones, default)) == (409, "zone_exists")
    for pattern in ("offers", "/**", "/a**b"):
        bad = {**body, "pattern": pattern}
        assert problem(await stepped_up(t, "POST", zones, bad)) == (422, "invalid_zone")
    product = {"kind": "resource", "pattern": "Product", "reason": "The catalogue team owns it."}
    assert (await stepped_up(t, "POST", zones, product)).status_code == 201
    assert (await protection(t, site, "/goa", kind="product"))["protected"] is True

    shown = await t.made("viewer", "GET", f"/sites/{site['id']}", None)
    added = [z for z in shown["zones"] if z["source"] == "brand"]
    assert [(z["kind"], z["pattern"]) for z in added] == [
        ("path", "/offers/**"),
        ("resource", "product"),
    ]
    assert all(z["id"] is not None for z in added)

    # Removing one needs the same; defaults have no id and cannot be removed.
    path = f"{zones}/{zone['id']}"
    assert problem(await t.call("owner", "DELETE", path))[0] == 401
    assert (await protection(t, site, "/offers/diwali"))["protected"] is True
    assert (await stepped_up(t, "DELETE", path)).status_code == 204
    assert (await protection(t, site, "/offers/diwali"))["protected"] is False
    assert (await stepped_up(t, "DELETE", path)).status_code == 204  # already removed
    assert problem(await stepped_up(t, "DELETE", f"{zones}/{uuid4()}")) == (404, "not_found")
    assert await audit_actions(t, test_db) == [
        "website.site_added",
        "website.zone_added",
        "website.zone_added",
        "website.zone_removed",
    ]


async def test_sites_are_kept_to_their_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    site = await wordpress_site(t)
    other = await team(client, test_db)
    assert problem(await other.call("owner", "GET", f"/sites/{site['id']}")) == (404, "not_found")
    assert (await other.call("owner", "GET", "/sites")).json() == []
    elsewhere = await client.get(f"{t.base}/sites", headers=auth(other.subs["owner"]))
    assert elsewhere.status_code in (403, 404)
    # Another organization's CMS account cannot back this brand's site.
    theirs = await connect(other, "simulated_shopify", "their-shop")
    r = await t.call(
        "owner", "POST", "/sites", {"name": "x", "integration_account_id": theirs["id"]}
    )
    assert problem(r) == (404, "not_found")


async def test_the_database_holds_the_rules(t: Team, test_db: DbHandles) -> None:
    site = await wordpress_site(t)
    ctx = OrgContext(UUID(t.org), "system", None)
    for statement in (
        "UPDATE site SET base_url = 'http://x.com' WHERE id = :id",
        "UPDATE site SET domain_verified_at = NULL WHERE id = :id",
        "UPDATE site SET status = 'archived' WHERE id = :id",
        "DELETE FROM site WHERE id = :id",
    ):
        with pytest.raises(Exception) as refused:  # noqa: PT011 (check, FK or privilege)
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": site["id"]})
        assert isinstance(refused.value, IntegrityError) or "permission denied" in str(
            refused.value
        )
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(Site, UUID(site["id"]))
        assert row is not None
        assert row.status == "active"
