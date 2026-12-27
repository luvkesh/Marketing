"""Internal links (backlog 6.10.1): once a new page is published and verified, code proposes
links to it from related pages of the same site, each naming its source page and its anchor
text; a person makes one a site change draft, which is reviewed and published through the
Action Gateway like any other change. Protected pages are never proposed or drafted."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors.sdk import PageRead
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.website import links, zones
from mos.website.models import MAX_LINKS_PER_PAGE, SiteLinkProposal
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_site_changes import act, drafted, page_at
from tests.test_site_publishing import (
    approved,
    public,
    queued,
    send,
    site_at,
    system,
    wordpress,
)
from tests.test_sites import stepped_up

GOA_PAGE = {
    "title": "Cheap fares to Goa",
    "body": "<p>Our lowest fares to Goa, month by month, from every metro.</p>",
    "meta_description": "The lowest fares to Goa from every metro, month by month, so a "
    "beach trip costs less.",
}
SLUG = "cheap-fares-to-goa"
HREF = f"/blog/{SLUG}"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def path_of(site: dict[str, Any], change: dict[str, Any], rest: str = "") -> str:
    return f"/sites/{site['id']}/changes/{change['id']}/link-proposals{rest}"


async def proposals(t: Team, site: dict[str, Any], change: dict[str, Any]) -> list[Any]:
    r = await t.call("viewer", "GET", path_of(site, change))
    assert r.status_code == 200, r.text
    found: list[Any] = r.json()
    return found


async def live_page(
    t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any]
) -> dict[str, Any]:
    change = await approved(t, site, page_kind="post", slug=SLUG, fields=GOA_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, store, change["id"]) == "published"
    return change


async def audits(t: Team, test_db: DbHandles, entity: str) -> list[str]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == entity, AuditEvent.action.like("website.link%"))
            .order_by(AuditEvent.occurred_at, AuditEvent.id)
        )
        return list(rows)


# --- code, offline -----------------------------------------------------------------------


def page(path: str, title: str, body: str, kind: str = "page") -> PageRead:
    return PageRead(
        ref=path, kind=kind, path=path, status="live", version="1",
        fields={"title": title, "body": body}, url=None, raw=b"",
    )  # fmt: skip


def target() -> links.Target:
    body = links.read("<h2>Monsoon fares</h2><p>x</p>")
    return links.Target(
        path=HREF,
        terms=links.terms("Cheap fares to Goa", *body.headings),
        phrases=links.phrases("Cheap fares to Goa", *body.headings),
    )


def test_anchor_text_is_found_verbatim_outside_links_and_headings() -> None:
    body = links.read(
        "<h1>Fares to Goa</h1><p>See <a href='/x'>fares to Goa</a> or our "
        "<strong>Fares to  Goa</strong> list &amp; more.</p>"
    )
    anchor = links.find_anchor(body, links.phrases("Cheap fares to Goa"))
    assert anchor is not None
    assert anchor.text == "Fares to  Goa"
    source = (
        "<h1>Fares to Goa</h1><p>See <a href='/x'>fares to Goa</a> or our "
        "<strong>Fares to  Goa</strong> list &amp; more.</p>"
    )
    assert source[anchor.start : anchor.end] == "Fares to  Goa"
    assert links.linked(source, anchor, HREF).count(f'<a href="{HREF}">Fares to  Goa</a>') == 1
    assert body.headings == ("Fares to Goa",)
    # Phrases never start or end with a common word.
    assert ("to", "goa") not in links.phrases("Cheap fares to Goa")
    assert links.phrases("Cheap fares to Goa")[0] == ("cheap", "fares", "to", "goa")
    # The exact text a person was shown, and nothing that only looks like it.
    assert links.anchor_at(body, "Fares to  Goa") is not None
    assert links.anchor_at(body, "fares to goa") is None


def test_related_pages_are_chosen_in_code_and_protected_ones_never() -> None:
    every = (*zones.DEFAULTS, zones.Zone("path", "/press/**", "Kept by PR.", "brand"))
    website = wordpress().website
    pages = [
        page("/flights-to-goa", "Flights to Goa", "<p>Compare fares to Goa today.</p>"),
        page("/goa-guide", "Goa guide", "<p>Beaches. Book cheap fares to Goa now.</p>"),
        page("/press/goa", "Goa in the news", "<p>Our fares to Goa were praised.</p>"),
        page("/refund-policy", "Goa refunds", "<p>Fares to Goa are refunded.</p>"),
        page("/about", "About us", "<p>We sell fares to Goa.</p>"),
        page("/linked", "Goa deals", f"<p>Fares to Goa: <a href='{HREF}'>here</a>.</p>"),
        page(HREF, "Cheap fares to Goa", "<p>Cheap fares to Goa.</p>", kind="post"),
        page("/theme", "Goa theme", "<p>fares to Goa</p>", kind="theme"),
    ]
    found = links.candidates(target(), pages, every, website, "https://a.example")
    assert [(f.path, f.anchor.text, f.shared) for f in found] == [
        ("/goa-guide", "cheap fares to Goa", ("goa",)),
        ("/flights-to-goa", "fares to Goa", ("goa",)),
    ]
    # An absolute link to the page counts as a link already.
    absolute = page(
        "/x",
        "Goa",
        "<p>fares to Goa <a href='https://a.example/blog/cheap-fares-to-goa/'>.</a></p>",
    )
    assert links.candidates(target(), [absolute], every, website, "https://a.example") == []
    many = [page(f"/goa-{i}", f"Goa {i}", "<p>fares to Goa</p>") for i in range(9)]
    assert len(links.candidates(target(), many, every, website, "https://a.example")) == (
        MAX_LINKS_PER_PAGE
    )


# --- through the API ---------------------------------------------------------------------


@pytest.mark.integration
async def test_a_live_page_gets_link_proposals_a_person_drafts_and_publishes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    change = await live_page(t, test_db, s3_store, site)
    # Made as the page went live: the Goa page shares its topic and has the words.
    (proposal,) = await proposals(t, site, change)
    goa = await page_at(t, site, "/flights-to-goa")
    assert proposal["source"] == {
        "ref": goa["ref"],
        "kind": "page",
        "path": "/flights-to-goa",
        "title": "Flights to Goa",
        "version": goa["version"],
    }
    assert proposal["anchor_text"] == "fares to Goa"
    assert proposal["context"] == "Compare fares to Goa from every metro."
    assert proposal["href"] == HREF
    assert proposal["shared_terms"] == ["goa"]
    assert proposal["status"] == "proposed"
    assert proposal["asked_by"] is None
    assert proposal["data_realm"] == "demo"
    assert await audits(t, test_db, change["id"]) == ["website.link_proposals_made"]

    # A viewer cannot draft it; a marketer drafts it as an update of the Goa page.
    number = proposal["number"]
    r = await t.call("viewer", "POST", path_of(site, change, f"/{number}/draft"))
    assert r.status_code == 403
    r = await t.call("marketer", "POST", path_of(site, change, f"/{number}/draft"))
    assert r.status_code == 201, r.text
    made = r.json()
    update = made["change"]
    assert made["proposal"]["status"] == "drafted"
    assert made["proposal"]["change_id"] == update["id"]
    assert update["kind"] == "update"
    assert update["page_ref"] == goa["ref"]
    assert update["status"] == "draft"
    assert update["fields"]["body"] == (
        f'<h1>Flights to Goa</h1><p>Compare <a href="{HREF}">fares to Goa</a> from every metro.</p>'
    )
    r = await t.call("marketer", "POST", path_of(site, change, f"/{number}/draft"))
    assert problem(r) == (409, "already_decided")

    # Reviewed by someone else and published through the gateway like any other change.
    assert (await act(t, site, "marketer", update, "submit")).status_code == 200
    decided = await act(t, site, "approver", update, "decision", {"decision": "approved"})
    assert decided.status_code == 200, decided.text
    await queued(t, site, update)
    assert await send(t, test_db, s3_store, update["id"]) == "published"
    assert f'<a href="{HREF}">fares to Goa</a>' in (await public(t, ref, "/flights-to-goa"))[1]

    # Asked again: the page links already and its proposal stays drafted.
    r = await t.call("marketer", "POST", path_of(site, change))
    assert r.status_code == 200, r.text
    assert [(p["number"], p["status"]) for p in r.json()] == [(number, "drafted")]
    assert await audits(t, test_db, change["id"]) == [
        "website.link_proposals_made",
        "website.link_proposal_drafted",
        "website.link_proposals_made",
    ]


@pytest.mark.integration
async def test_drafts_are_refused_when_the_page_moved_on_and_zones_always_win(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    goa = await page_at(t, site, "/flights-to-goa")
    # An open change to the Goa page is never superseded by a proposal.
    other = await drafted(t, site, page_ref=goa["ref"], fields={"title": "Goa flights"})
    change = await live_page(t, test_db, s3_store, site)
    (proposal,) = await proposals(t, site, change)
    draft = path_of(site, change, f"/{proposal['number']}/draft")
    assert problem(await t.call("marketer", "POST", draft)) == (409, "change_open")
    rejected = await act(t, site, "marketer", other, "submit")
    assert rejected.status_code == 200
    note = {"decision": "rejected", "note": "not now"}
    assert (await act(t, site, "approver", other, "decision", note)).status_code == 200

    # Someone rewrote the page in the CMS: the anchor text is gone.
    wordpress().edit_on_site(ref, "/flights-to-goa", body="<p>Compare prices for Goa.</p>")
    assert problem(await t.call("marketer", "POST", draft)) == (409, "anchor_missing")
    wordpress().edit_on_site(ref, "/flights-to-goa", body="<p>Compare fares to Goa.</p>")

    # A brand zone added since covers the page: the draft is refused before anything else.
    zone = {"kind": "path", "pattern": "/flights-to-goa", "reason": "The SEO team keeps it."}
    assert (await stepped_up(t, "POST", f"/sites/{site['id']}/zones", zone)).status_code == 201
    assert problem(await t.call("marketer", "POST", draft)) == (409, "protected_zone")
    # And asking again proposes nothing there; the waiting proposal is replaced.
    r = await t.call("marketer", "POST", path_of(site, change))
    assert r.status_code == 200, r.text
    assert [p["status"] for p in r.json()] == ["stale"]
    assert problem(await t.call("marketer", "POST", draft)) == (409, "already_decided")


@pytest.mark.integration
async def test_proposals_are_dismissed_with_a_note_and_not_made_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    change = await live_page(t, test_db, s3_store, site)
    (proposal,) = await proposals(t, site, change)
    dismiss = path_of(site, change, f"/{proposal['number']}/dismiss")
    r = await t.call("marketer", "POST", dismiss, {"note": "That page is being retired."})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "dismissed"
    assert r.json()["note"] == "That page is being retired."
    r = await t.call("marketer", "POST", path_of(site, change))
    assert [(p["number"], p["status"]) for p in r.json()] == [(proposal["number"], "dismissed")]
    assert problem(await t.call("marketer", "POST", dismiss, {})) == (409, "already_decided")
    assert (
        await t.call("marketer", "POST", path_of(site, change, "/9/dismiss"), {})
    ).status_code == 404
    # Only a live new page gets proposals.
    goa = await page_at(t, site, "/flights-to-goa")
    update = await drafted(t, site, page_ref=goa["ref"], fields={"title": "Goa flights"})
    assert problem(await t.call("marketer", "POST", path_of(site, update))) == (
        409,
        "not_a_live_new_page",
    )
    assert await proposals(t, site, update) == []


@pytest.mark.integration
async def test_link_proposals_stay_in_their_organization(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    change = await live_page(t, test_db, s3_store, site)
    (proposal,) = await proposals(t, site, change)
    other = await team(client, test_db)
    base = f"/api/v1/orgs/{other.org}/brands/{other.brand}"
    path = f"{base}{path_of(site, change)}"
    headers = auth(other.subs["owner"])
    assert (await client.get(path, headers=headers)).status_code == 404
    for step in ("", f"/{proposal['number']}/draft", f"/{proposal['number']}/dismiss"):
        r = await client.post(f"{path}{step}", json={}, headers=headers)
        assert problem(r) == (404, "not_found"), step
    # Another organization's own session sees no row of it.
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert (await session.scalars(select(SiteLinkProposal))).all() == []
    assert (await proposals(t, site, change))[0]["status"] == "proposed"
