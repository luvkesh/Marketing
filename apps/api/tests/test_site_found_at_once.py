"""Found at once (backlog 6.9.4): a new page counts as published only once the CMS's own
sitemap, read back in the same execution, lists it with its ``lastmod``; the site's
``llms.txt`` gains the page in that execution where the CMS can serve it; then Search
Console resubmits the sitemap and IndexNow is told, each through the Action Gateway, and a
step that fails is recorded with its reason without undoing the page."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors import indexnow, registry, sitemaps
from mos.connectors.sdk import SitemapEntry, Verification
from mos.connectors.simulated.pages import SimulatedSearchConsole
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.website.models import SiteChangeFollowUp
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publications import connect
from tests.test_site_publishing import (
    NEW_PAGE,
    approved,
    demo,
    public,
    queued,
    requests_for,
    send,
    shown,
    site_at,
    system,
    wordpress,
)
from tests.test_sites import stepped_up

URLSET = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def follow_ups(t: Team, site: dict[str, Any], change_id: str) -> dict[str, dict[str, Any]]:
    path = f"/sites/{site['id']}/changes/{change_id}/follow-ups"
    r = await t.call("viewer", "GET", path)
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = r.json()
    steps = [f["step"] for f in found]
    assert len(steps) == len(set(steps)), steps
    return {f["step"]: f for f in found}


async def link(t: Team, site: dict[str, Any], ref: str | None = None) -> dict[str, Any]:
    """A simulated Search Console property for the site's domain, reading its pages."""
    search = await connect(t, "simulated_search_console", ref or site["domain"])
    path = f"/sites/{site['id']}/page-accounts"
    await t.made("owner", "PUT", path, {"account_ids": [search["id"]]})
    return search


def search_console() -> SimulatedSearchConsole:
    return cast("SimulatedSearchConsole", registry.get("simulated_search_console"))


async def publish_new(
    t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any], expect: str
) -> dict[str, Any]:
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, store, change["id"]) == expect
    return change


async def publish_request(t: Team, test_db: DbHandles, change_id: str) -> ActionRequest:
    (first,) = [
        r
        for r in await requests_for(t, test_db, change_id)
        if r.idempotency_key == f"site-change:{change_id}:1"
    ]
    return first


async def execution_of(t: Team, test_db: DbHandles, change_id: str) -> ActionExecution:
    asked = await publish_request(t, test_db, change_id)
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.scalar(
            select(ActionExecution).where(ActionExecution.action_request_id == asked.id)
        )
    assert row is not None
    return row


@pytest.mark.integration
async def test_a_new_page_is_published_once_its_sitemap_and_llms_txt_list_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    url = f"{site['base_url']}/blog/monsoon-offers"
    # Before: neither the sitemap nor llms.txt lists the page.
    assert url not in (await public(t, ref, "/sitemap.xml"))[1]
    assert url not in (await public(t, ref, "/llms.txt"))[1]

    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    asked = await publish_request(t, test_db, change["id"])
    assert asked.payload["llms_txt"] is True

    executed = await execution_of(t, test_db, change["id"])
    assert executed.verified
    assert executed.verification_detail is not None
    assert f"its sitemap {site['base_url']}/sitemap.xml lists it with lastmod" in (
        executed.verification_detail
    )
    sitemap = await wordpress().read_sitemap(demo(ref, t))
    (entry,) = [e for e in sitemap.entries if e.loc == url]
    assert entry.lastmod is not None
    assert entry.lastmod.date() == datetime.now(UTC).date()
    assert (
        f"- [Monsoon offers]({url}): {NEW_PAGE['meta_description']}"
        in (await public(t, ref, "/llms.txt"))[1]
    )
    found = await follow_ups(t, site, change["id"])
    assert found["llms_txt"]["outcome"] == "done"
    assert found["sitemap"]["outcome"] == "done"
    assert "lists it with lastmod" in found["sitemap"]["detail"]
    assert (await shown(t, site, change["id"]))["url"] == url


@pytest.mark.integration
async def test_a_new_page_missing_from_the_sitemap_read_back_is_not_published(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # The sitemap keeps serving the site as it was before (a cache).
    ref = f"wp-{uuid4().hex[:8]}:sitemap_stale"
    site = await site_at(t, ref)
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "failed"
    failed = await shown(t, site, change["id"])
    assert failed["reason"] == (
        f"The CMS took it, but its sitemap {site['base_url']}/sitemap.xml does not list the "
        "page yet. Rolling it back."
    )
    assert failed["verified_at"] is None
    executed = await execution_of(t, test_db, change["id"])
    assert not executed.verified
    # The rollback takes the page off the site and out of llms.txt again.
    listed = (await t.call("viewer", "GET", f"/sites/{site['id']}/changes")).json()
    (rollback,) = [c for c in listed if c["kind"] == "rollback"]
    assert await send(t, test_db, s3_store, rollback["id"]) == "published"
    assert (await public(t, ref, "/blog/monsoon-offers"))[0] == 404
    assert "/blog/monsoon-offers" not in (await public(t, ref, "/llms.txt"))[1]
    # A page that never published has no follow-ups.
    assert await follow_ups(t, site, change["id"]) == {}


@pytest.mark.integration
async def test_llms_txt_is_left_alone_where_a_protected_zone_covers_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    zone = {"kind": "path", "pattern": "/llms.txt", "reason": "The SEO team keeps it."}
    made = await stepped_up(t, "POST", f"/sites/{site['id']}/zones", zone)
    assert made.status_code == 201, made.text
    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    asked = await publish_request(t, test_db, change["id"])
    assert "llms_txt" not in asked.payload
    assert "/blog/monsoon-offers" not in (await public(t, ref, "/llms.txt"))[1]
    found = await follow_ups(t, site, change["id"])
    assert found["llms_txt"]["outcome"] == "skipped"


def test_sitemaps_are_read_by_the_protocol() -> None:
    raw = (
        URLSET + b"<url><loc> https://a.example/x </loc><lastmod>2026-12-17</lastmod></url>"
        b"<url><loc>https://a.example/y</loc><lastmod>2026-12-17T10:00:00Z</lastmod></url>"
        b"<url><loc>https://a.example/z</loc><lastmod>2026-12-17T10:00:00</lastmod></url>"
        b"<url><loc>https://a.example/w</loc></url><url><lastmod>2026-12-17</lastmod></url>"
        b"</urlset>"
    )
    entries = sitemaps.entries_of(raw)
    assert [e.loc for e in entries] == [f"https://a.example/{p}" for p in "xyzw"]
    assert entries[0].lastmod == datetime(2026, 12, 17, tzinfo=UTC)
    assert entries[1].lastmod == datetime(2026, 12, 17, 10, tzinfo=UTC)
    # A time without a zone is not a W3C datetime, and none is not zero.
    assert entries[2].lastmod is None
    assert entries[3].lastmod is None
    index = (
        b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<sitemap><loc>https://a.example/post-sitemap.xml</loc></sitemap></sitemapindex>"
    )
    assert sitemaps.parse(index) == ("sitemapindex", ("https://a.example/post-sitemap.xml",))
    with pytest.raises(sitemaps.SitemapError, match="index"):
        sitemaps.entries_of(index)
    for bad in (b"not xml", b"<rss></rss>"):
        with pytest.raises(sitemaps.SitemapError):
            sitemaps.parse(bad)
    entity = (
        b'<?xml version="1.0"?><!DOCTYPE u [<!ENTITY a "aaaa">]>'
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<url><loc>&a;</loc></url></urlset>"
    )
    with pytest.raises(sitemaps.SitemapError):
        sitemaps.parse(entity)


class _Sitemap:
    def __init__(self, *entries: SitemapEntry) -> None:
        self.entries = entries

    async def read_sitemap(self, account: object) -> object:
        from mos.connectors.sdk import SitemapRead

        return SitemapRead("https://a.example/sitemap.xml", self.entries, b"")


async def test_a_listing_needs_a_recent_lastmod() -> None:
    now = datetime(2026, 12, 17, 9, tzinfo=UTC)
    ok = Verification(True, "read back", "https://a.example/new")

    async def confirm(*entries: SitemapEntry) -> Verification:
        return await sitemaps.confirm_listed(
            _Sitemap(*entries),  # type: ignore[arg-type]
            demo("a"),
            ok,
            now,
        )

    assert (await confirm(SitemapEntry("https://a.example/new/", now))).verified
    # A date-only lastmod in the site's own time zone may read as the day before.
    assert (await confirm(SitemapEntry("https://a.example/new", now - timedelta(days=1)))).verified
    old = await confirm(SitemapEntry("https://a.example/new", now - timedelta(days=3)))
    assert not old.verified
    assert "older lastmod" in old.detail
    bare = await confirm(SitemapEntry("https://a.example/new", None))
    assert "without a lastmod" in bare.detail
    assert "does not list" in (await confirm(SitemapEntry("https://a.example/old", now))).detail


async def asked(t: Team, test_db: DbHandles, change_id: str, part: str) -> list[ActionRequest]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ActionRequest)
            .where(ActionRequest.idempotency_key.like(f"site-change:{change_id}:{part}%"))
            .order_by(ActionRequest.created_at, ActionRequest.id)
        )
        return list(rows)


@pytest.mark.integration
async def test_search_console_and_indexnow_are_told_through_the_gateway(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    search = await link(t, site)
    change = await publish_new(t, test_db, s3_store, site, "published")
    url = f"{site['base_url']}/blog/monsoon-offers"
    found = await follow_ups(t, site, change["id"])
    assert {s: f["outcome"] for s, f in found.items()} == {
        "sitemap": "done",
        "llms_txt": "done",
        "search_console": "done",
        "indexnow": "done",
    }

    # Search Console: the site's sitemap, resubmitted once through the person's request.
    (submit,) = await asked(t, test_db, change["id"], "sitemap")
    assert submit.action_type == "website.sitemap_submit"
    assert submit.idempotency_key == f"site-change:{change['id']}:sitemap:{search['id']}"
    assert submit.decision == "allow"
    (publish,) = [
        r for r in await requests_for(t, test_db, change["id"]) if r.idempotency_key.endswith(":1")
    ]
    assert (submit.requester_type, submit.requester_ref) == (
        publish.requester_type,
        publish.requester_ref,
    )
    sitemap = f"{site['base_url']}/sitemap.xml"
    assert submit.payload["sitemap_url"] == sitemap
    assert set(search_console().submitted(search["account_ref"])) == {sitemap}
    assert found["search_console"]["integration_account_id"] == search["id"]
    assert found["search_console"]["action_request_id"] == str(submit.id)
    assert "Search Console has the sitemap submitted" in found["search_console"]["detail"]

    # IndexNow: the site's key file is served, and the endpoint read it back.
    (notify,) = await asked(t, test_db, change["id"], "indexnow")
    assert notify.action_type == "website.indexnow_notify"
    key = str(notify.payload["key"])
    assert indexnow.KEY.fullmatch(key)
    assert notify.payload["urls"] == [url]
    assert await public(t, ref, indexnow.key_file_path(key)) == (200, key)
    host = site["base_url"].removeprefix("https://")
    assert {"host": host, "urls": [url]} in wordpress().indexnow.received
    shown_site = await t.made("viewer", "GET", f"/sites/{site['id']}", None)
    assert "indexnow_key" not in shown_site
    async with tenant_session(system(t), test_db.app_maker) as session:
        made = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_id == UUID(change["id"]))
            .where(AuditEvent.action == "website.change.follow_up")
            .order_by(AuditEvent.id)
        )
        assert len(list(made)) == 4

    # The next new page uses the same key; no second key file.
    second = await approved(t, site, page_kind="post", slug="winter-offers", fields=NEW_PAGE)
    await queued(t, site, second)
    assert await send(t, test_db, s3_store, second["id"]) == "published"
    (again,) = await asked(t, test_db, second["id"], "indexnow")
    assert again.payload["key"] == key


@pytest.mark.integration
async def test_a_failed_notification_never_undoes_the_page(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    # The CMS does not keep the key file (IndexNow answers 403), and the Search Console
    # sign-in only reads (Google answers 403: signed in again).
    ref = f"wp-{uuid4().hex[:8]}:indexnow_rejected"
    site = await site_at(t, ref)
    search = await link(t, site, f"{site['domain']}:sitemap_refused")
    change = await publish_new(t, test_db, s3_store, site, "published")
    assert (await public(t, ref, "/blog/monsoon-offers"))[0] == 200
    assert (await shown(t, site, change["id"]))["status"] == "published"
    found = await follow_ups(t, site, change["id"])
    assert found["sitemap"]["outcome"] == "done"
    assert found["indexnow"]["outcome"] == "failed"
    assert "IndexNow: the key is not valid" in found["indexnow"]["detail"]
    assert found["search_console"]["outcome"] == "failed"
    assert "credential expired" in found["search_console"]["detail"]
    accounts = {a["id"]: a for a in (await t.call("viewer", "GET", "/integrations")).json()}
    assert accounts[search["id"]]["status"] == "expired"
    # Nothing is sent again by another attempt: the change is final.
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    assert len(await asked(t, test_db, change["id"], "indexnow")) == 1


@pytest.mark.integration
async def test_notifications_held_by_a_policy_rule_are_recorded_not_sent(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    ref = f"wp-{uuid4().hex[:8]}"
    site = await site_at(t, ref)
    await link(t, site)
    rules = [
        {
            "id": "tell-search-engines",
            "description": "Telling search engines needs approval",
            "scope": {"action_types": ["website.sitemap_submit", "website.indexnow_notify"]},
            "when": {"kind": "number_above", "path": "not_there", "value": 0},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    change = await publish_new(t, test_db, s3_store, site, "published")
    found = await follow_ups(t, site, change["id"])
    for step in ("search_console", "indexnow"):
        assert found[step]["outcome"] == "held"
        assert found[step]["detail"].startswith("Your controls want an approval for it")
    host = site["base_url"].removeprefix("https://")
    assert all(r["host"] != host for r in wordpress().indexnow.received)
    assert search_console().submitted(site["domain"]) == {}
    # No approval is opened: nothing would send it after a person decided.
    held = [UUID(found[s]["action_request_id"]) for s in ("search_console", "indexnow")]
    async with tenant_session(system(t), test_db.app_maker) as session:
        opened = await session.scalars(
            select(Approval.id).where(Approval.action_request_id.in_(held))
        )
        assert list(opened) == []


@pytest.mark.integration
async def test_without_a_linked_search_console_account_the_step_is_skipped(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    change = await publish_new(t, test_db, s3_store, site, "published")
    found = await follow_ups(t, site, change["id"])
    assert found["search_console"]["outcome"] == "skipped"
    assert found["indexnow"]["outcome"] == "done"


@pytest.mark.integration
async def test_follow_ups_are_kept_per_organization(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    change = await publish_new(t, test_db, s3_store, site, "published")
    other = await team(client, test_db)
    async with tenant_session(system(other), test_db.app_maker) as session:
        seen = await session.scalars(
            select(SiteChangeFollowUp.id).where(
                SiteChangeFollowUp.site_change_id == UUID(change["id"])
            )
        )
        assert list(seen) == []
    path = f"/sites/{site['id']}/changes/{change['id']}/follow-ups"
    r = await client.get(f"{other.base}{path}", headers=auth(other.subs["owner"]))
    assert r.status_code == 404
    async with tenant_session(system(t), test_db.app_maker) as session:
        mine = await session.scalars(
            select(SiteChangeFollowUp.step)
            .where(SiteChangeFollowUp.site_change_id == UUID(change["id"]))
            .order_by(SiteChangeFollowUp.created_at, SiteChangeFollowUp.id)
        )
        assert list(mine) == ["sitemap", "llms_txt", "search_console", "indexnow"]
