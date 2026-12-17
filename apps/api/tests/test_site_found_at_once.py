"""Found at once (backlog 6.9.4, part 1): a new page counts as published only once the CMS's
own sitemap, read back in the same execution, lists it with its ``lastmod``; the site's
``llms.txt`` gains the page in that execution where the CMS can serve it."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.connectors import sitemaps
from mos.connectors.sdk import SitemapEntry, Verification
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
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


async def published_event(t: Team, test_db: DbHandles, change_id: str) -> dict[str, object]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        data = await session.scalar(
            select(OutboxEvent.data)
            .where(
                OutboxEvent.entity_id == UUID(change_id),
                OutboxEvent.event_type == "website.change.published",
            )
            .order_by(OutboxEvent.id)
        )
    assert data is not None
    return dict(data)


async def execution_of(t: Team, test_db: DbHandles, change_id: str) -> ActionExecution:
    (asked, *_) = await requests_for(t, test_db, change_id)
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
    assert url not in (await public(ref, "/sitemap.xml"))[1]
    assert url not in (await public(ref, "/llms.txt"))[1]

    change = await approved(t, site, page_kind="post", slug="monsoon-offers", fields=NEW_PAGE)
    await queued(t, site, change)
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    (asked,) = await requests_for(t, test_db, change["id"])
    assert asked.payload["llms_txt"] is True

    executed = await execution_of(t, test_db, change["id"])
    assert executed.verified
    assert executed.verification_detail is not None
    assert f"its sitemap {site['base_url']}/sitemap.xml lists it with lastmod" in (
        executed.verification_detail
    )
    sitemap = await wordpress().read_sitemap(demo(ref))
    (entry,) = [e for e in sitemap.entries if e.loc == url]
    assert entry.lastmod is not None
    assert entry.lastmod.date() == datetime.now(UTC).date()
    assert (
        f"- [Monsoon offers]({url}): {NEW_PAGE['meta_description']}"
        in (await public(ref, "/llms.txt"))[1]
    )
    found = await published_event(t, test_db, change["id"])
    assert found["llms_txt"] == "listed"
    assert "lists it with lastmod" in str(found["sitemap"])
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
    assert (await public(ref, "/blog/monsoon-offers"))[0] == 404
    assert "/blog/monsoon-offers" not in (await public(ref, "/llms.txt"))[1]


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
    (asked,) = await requests_for(t, test_db, change["id"])
    assert "llms_txt" not in asked.payload
    assert "/blog/monsoon-offers" not in (await public(ref, "/llms.txt"))[1]
    found = await published_event(t, test_db, change["id"])
    assert str(found["llms_txt"]).startswith("not served")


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
