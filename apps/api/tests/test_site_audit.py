"""A technical audit of a site from a finished read of it (backlog 6.3.3): status codes,
titles and descriptions, canonicals, noindex, broken links and sitemap coverage, found from
what the read stored; issues open until a later read no longer finds them. The fake web
from test_research_fetch stands in for DNS and HTTP."""

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import SiteAuditReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import SiteAuditWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.research import capture as captures
from mos.research import site as sites
from mos.website import audit as site_audits
from mos.website import page_facts
from mos.website.models import SiteAudit
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_outbox_relay import drain
from tests.test_research import brand
from tests.test_research_fetch import FakeWeb

HOST = "example.test"
ROBOTS = f"User-agent: *\nSitemap: https://{HOST}/sitemap.xml\n"


def sitemap(*paths: str) -> bytes:
    urls = "".join(f"<url><loc>https://{HOST}{p}</loc></url>" for p in paths)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    ).encode()


def html(
    title: str | None,
    *,
    description: str | None = None,
    canonicals: tuple[str, ...] = (),
    robots: str | None = None,
    links: tuple[str, ...] = (),
) -> bytes:
    head = f"<title>{title}</title>" if title is not None else ""
    if description is not None:
        head += f'<meta name="description" content="{description}">'
    head += "".join(f'<link rel="canonical" href="{c}">' for c in canonicals)
    if robots is not None:
        head += f'<meta name="robots" content="{robots}">'
    body = "".join(f'<a href="{href}">a link</a>' for href in links)
    return f"<html><head>{head}</head><body><p>Some text.</p>{body}</body></html>".encode()


def first_site() -> FakeWeb:
    """A site with one of almost every issue."""
    web = FakeWeb()
    web.site(HOST, robots=ROBOTS)
    web.site(f"www.{HOST}", robots=ROBOTS)
    web.text(
        HOST,
        "/sitemap.xml",
        sitemap("/", "/about", "/flights", "/old", "/gone", "/hidden"),
        "text/xml",
    )
    page = "text/html; charset=utf-8"
    web.text(
        HOST,
        "/",
        html(
            "Example Travel",
            description="Flights and hotels",
            canonicals=(f"https://{HOST}/",),
            links=(
                "/about",
                "/about#team",
                "/gone",
                "/unlisted",
                "mailto:hello@example.test",
                "https://other.test/x",
                "/brochure.pdf",
                "/search?q=goa",
                f"http://www.{HOST}/flights",
            ),
        ),
        page,
    )
    web.text(HOST, "/about", html("Example Travel", description="Flights and hotels"), page)
    web.text(
        HOST,
        "/flights",
        html(
            "Flights",
            description="Cheap flights",
            canonicals=("https://other.test/flights", f"https://{HOST}/flights"),
        ),
        page,
    )
    web.redirect(HOST, "/old", "/new")
    web.text(HOST, "/new", html("New page", description="New", canonicals=("/gone",)), page)
    web.text(HOST, "/hidden", html("Hidden", robots="noindex, follow"), page)
    return web


def fixed_site() -> FakeWeb:
    """The same site once its pages were changed: the about page has its own title,
    description and canonical, the missing page is back, the home page no longer links to
    a page the sitemap does not list."""
    web = first_site()
    page = "text/html; charset=utf-8"
    web.text(
        HOST,
        "/",
        html(
            "Example Travel",
            description="Flights and hotels",
            canonicals=(f"https://{HOST}/",),
            links=("/about", "/gone"),
        ),
        page,
    )
    web.text(
        HOST,
        "/about",
        html("About us", description="Who we are", canonicals=(f"https://{HOST}/about",)),
        page,
    )
    web.text(
        HOST,
        "/gone",
        html("Back again", description="Back", canonicals=(f"https://{HOST}/gone",)),
        page,
    )
    return web


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def site_base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/sites"


async def add_site(client: AsyncClient, b: dict[str, str]) -> dict[str, Any]:
    made = await client.post(
        site_base(b),
        json={"name": "Main site", "base_url": f"https://{HOST}"},
        headers=auth(b["owner"]),
    )
    assert made.status_code == 201, made.text
    site: dict[str, Any] = made.json()
    return site


async def ask_read(client: AsyncClient, b: dict[str, str]) -> UUID:
    r = await client.post(
        f"{b['base']}/site-reads",
        json={"domain": HOST, "confirm": True},
        headers=auth(b["owner"]),
    )
    assert r.status_code == 202, r.text
    return UUID(r.json()["id"])


async def read_site(
    client: AsyncClient,
    test_db: DbHandles,
    store: S3ObjectStore,
    b: dict[str, str],
    web: FakeWeb,
    *,
    unreachable: tuple[str, ...] = (),
) -> UUID:
    """What the SiteRead workflow does, without Temporal: the pages in ``unreachable`` are
    recorded as failed after retries."""
    read_id = await ask_read(client, b)
    org, fetcher = UUID(b["org"]), web.fetcher()
    ids = await sites.discover(test_db.app_maker, fetcher, org, read_id, store)
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        urls = {p.id: p.url for p in await sites.pages(session, read_id)}
    for capture_id in ids:
        if urls[capture_id] in unreachable:
            await captures.fail(test_db.app_maker, org, capture_id, "http_status", "503")
        else:
            await captures.capture(test_db.app_maker, store, fetcher, org, capture_id)
    await sites.finish(test_db.app_maker, org, read_id)
    return read_id


async def issues(
    client: AsyncClient, b: dict[str, str], site: dict[str, Any], status: str = "open"
) -> list[dict[str, Any]]:
    r = await client.get(
        f"{site_base(b)}/{site['id']}/audit-issues?status={status}", headers=auth(b["owner"])
    )
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = r.json()
    return found


def kinds(found: list[dict[str, Any]]) -> list[tuple[str, str, str | None]]:
    return sorted((i["kind"], i["path"], i["subject"]) for i in found)


# --- the parser ---------------------------------------------------------------------------


def test_the_facts_of_a_page() -> None:
    page = b"""<html><head><base href="https://example.test/en/">
    <title>  Flights
      to Goa </title><meta name="Description" content="Cheap &amp; quick">
    <link rel="Canonical alternate" href="goa"><meta name="googlebot" content="NOINDEX">
    </head><body><svg><title>An icon</title></svg>
    <a href="deals#top">x</a><a href="deals">again</a><a href="mailto:a@b.test">mail</a>
    <a href="javascript:void(0)">js</a><a href="//cdn.example.test/x.pdf">file</a>
    <a href="https://other.test/">elsewhere</a>
    <a href="\\/\\/files.example.test/guide.pdf">escaped slashes</a></body></html>"""
    found = page_facts.run("https://example.test/goa", page)
    assert found == {
        "ok": True,
        "titles": ["Flights to Goa"],
        "descriptions": ["Cheap & quick"],
        "canonicals": ["https://example.test/en/goa"],
        "robots": ["noindex"],
        "links": [
            "https://example.test/en/deals",
            "https://cdn.example.test/x.pdf",
            "https://other.test/",
            # Read as a browser reads it, not as a path of this site.
            "https://files.example.test/guide.pdf",
        ],
        "links_truncated": False,
    }
    # An unclosed title still counts; a page without a head has no facts but its links.
    assert page_facts.run("https://example.test/", b"<title>Open")["titles"] == ["Open"]
    bare = page_facts.run("https://example.test/", b"<p>Hi</p>")
    assert (bare["titles"], bare["canonicals"]) == ([], [])


async def test_the_facts_are_read_in_a_child_process() -> None:
    found = await page_facts.read(html("Hello", links=("/a",)), "https://example.test/")
    assert (found.titles, found.links) == (["Hello"], ["https://example.test/a"])


def test_one_page_whatever_its_scheme_or_www() -> None:
    assert site_audits.page_key("http://www.Example.test/a?b=1#c") == "example.test/a?b=1"
    assert site_audits.page_key("https://example.test") == "example.test/"
    assert site_audits.page_key("ftp://example.test/") is None


# --- audits ---------------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_site_audit_finds_issues_and_a_re_read_closes_the_fixed_ones(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    org = UUID(b["org"])
    site = await add_site(client, b)
    read_id = await read_site(client, test_db, s3_store, b, first_site())

    made = await site_audits.audit_read(test_db.app_maker, s3_store, org, read_id)
    assert made is not None
    assert (made.pages_audited, made.pages_unread, made.sitemap_read) == (5, 1, True)
    assert (made.found, made.opened, made.fixed, made.truncated) == (15, 15, 0, [])
    found = await issues(client, b, site)
    u = f"https://{HOST}"
    assert kinds(found) == sorted(
        [
            ("http_error", "/gone", None),
            ("redirect", "/old", f"{u}/new"),
            ("noindex", "/hidden", None),
            ("duplicate_title", "/", None),
            ("duplicate_title", "/about", None),
            ("missing_description", "/hidden", None),
            ("duplicate_description", "/", None),
            ("duplicate_description", "/about", None),
            ("missing_canonical", "/about", None),
            ("missing_canonical", "/hidden", None),
            ("multiple_canonicals", "/flights", None),
            ("canonical_off_site", "/flights", "https://other.test/flights"),
            ("canonical_broken", "/new", f"{u}/gone"),
            ("broken_link", "/", f"{u}/gone"),
            ("not_in_sitemap", "/", f"{u}/unlisted"),
        ]
    )
    # Most severe first, each saying what is wrong.
    assert [i["severity"] for i in found] == ["high"] * 4 + ["medium"] * 5 + ["low"] * 6
    by_kind = {(i["kind"], i["path"]): i for i in found}
    assert by_kind[("http_error", "/gone")]["detail"] == "The page answered 404."
    assert (
        by_kind[("duplicate_title", "/")]["detail"]
        == 'Same title as 1 other page: "Example Travel"'
    )
    assert by_kind[("broken_link", "/")]["detail"] == (
        f"The page links to {u}/gone, which answered 404."
    )
    assert "noindex, follow" in by_kind[("noindex", "/hidden")]["detail"]

    # The same read again changes nothing.
    again = await site_audits.audit_read(test_db.app_maker, s3_store, org, read_id)
    assert again is not None
    assert again.id == made.id

    # The pages are fixed (as site changes would) and the site is read again.
    second = await read_site(client, test_db, s3_store, b, fixed_site())
    later = await site_audits.audit_read(test_db.app_maker, s3_store, org, second)
    assert later is not None
    assert (later.found, later.opened, later.fixed) == (6, 0, 9)
    still = await issues(client, b, site)
    assert kinds(still) == sorted(
        [
            ("redirect", "/old", f"{u}/new"),
            ("noindex", "/hidden", None),
            ("missing_description", "/hidden", None),
            ("missing_canonical", "/hidden", None),
            ("multiple_canonicals", "/flights", None),
            ("canonical_off_site", "/flights", "https://other.test/flights"),
        ]
    )
    assert {i["last_audit_id"] for i in still} == {str(later.id)}
    assert {i["first_audit_id"] for i in still} == {str(made.id)}
    gone = await issues(client, b, site, "fixed")
    assert len(gone) == 9
    assert {i["fixed_audit_id"] for i in gone} == {str(later.id)}

    listed = await client.get(f"{site_base(b)}/{site['id']}/audits", headers=auth(b["owner"]))
    assert [a["id"] for a in listed.json()] == [str(later.id), str(made.id)]
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        events = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "website.site_audited")
            .order_by(AuditEvent.seq)
        )
        audited = [(e.entity_id, e.data["opened"], e.data["fixed"]) for e in events]
    assert audited == [(made.id, 15, 0), (later.id, 0, 9)]


@pytest.mark.integration
async def test_without_a_sitemap_and_with_unreachable_pages(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    org = UUID(b["org"])
    # No site at the domain yet: a read audits nothing.
    web = FakeWeb()
    web.site(HOST, robots=404)
    web.site(f"www.{HOST}", robots=404)
    early = await read_site(client, test_db, s3_store, b, web, unreachable=(f"https://{HOST}/",))
    assert await site_audits.audit_read(test_db.app_maker, s3_store, org, early) is None
    site = await add_site(client, b)
    web.text(HOST, "/", html("Home", description="Hi", canonicals=("/",)), "text/html")
    newer = await read_site(client, test_db, s3_store, b, web)
    made = await site_audits.audit_read(test_db.app_maker, s3_store, org, newer)
    assert made is not None
    assert kinds(await issues(client, b, site)) == [("no_sitemap", "/", None)]
    # A read older than the site's latest audit changes nothing.
    assert await site_audits.audit_read(test_db.app_maker, s3_store, org, early) is None

    # Unreachable now, with a sitemap: the page's issue opens and the sitemap one closes.
    web.site(HOST, robots=ROBOTS)
    web.text(HOST, "/sitemap.xml", sitemap("/"), "application/xml")
    third = await read_site(client, test_db, s3_store, b, web, unreachable=(f"https://{HOST}/",))
    last = await site_audits.audit_read(test_db.app_maker, s3_store, org, third)
    assert last is not None
    assert (last.pages_audited, last.pages_unread, last.opened, last.fixed) == (0, 1, 1, 1)
    (down,) = await issues(client, b, site)
    assert (down["kind"], down["severity"]) == ("unreachable", "high")
    assert down["detail"] == "The page could not be read after several tries (503)."


@pytest.mark.integration
async def test_audits_are_read_by_the_brand_and_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    site = await add_site(client, b)
    read_id = await read_site(client, test_db, s3_store, b, first_site())
    await site_audits.audit_read(test_db.app_maker, s3_store, UUID(b["org"]), read_id)
    owner = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner, "viewer")
    seen = await client.get(f"{site_base(b)}/{site['id']}/audit-issues", headers=auth(viewer))
    assert (seen.status_code, len(seen.json())) == (200, 15)
    other = await brand(client)
    for suffix in ("/audits", "/audit-issues", "/audit-issues?status=fixed"):
        r = await client.get(
            f"/api/v1/orgs/{other['org']}/brands/{other['brand']}/sites/{site['id']}{suffix}",
            headers=auth(other["owner"]),
        )
        assert r.status_code == 404, (suffix, r.text)
    bad = await client.get(
        f"{site_base(b)}/{site['id']}/audit-issues?status=closed", headers=auth(viewer)
    )
    assert bad.status_code == 422


# --- in the worker ----------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
async def test_a_finished_read_is_audited_in_the_worker(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    b = await brand(client)
    site = await add_site(client, b)
    await drain(relay_maker)
    read_id = await read_site(client, test_db, s3_store, b, first_site())
    async with tenant_session(
        OrgContext(UUID(b["org"]), "system", None), test_db.app_maker
    ) as session:
        (event,) = list(
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "research.site_read_finished")
            )
        )
    assert (event.entity_id, event.data) == (read_id, {"domain": HOST})
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    worker = build_worker(temporal_client, settings, "orchestration", deps)
    try:
        async with worker:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                SiteAuditWorkflow.run, f"site-audit:{read_id}"
            )
            report: SiteAuditReport = await asyncio.wait_for(handle.result(), timeout=120)
            # Delivered again, the same event starts nothing new.
            await relay.deliver(event)
    finally:
        await redis.aclose()
    assert (report.found, report.opened) == (15, 15)
    async with tenant_session(
        OrgContext(UUID(b["org"]), "system", None), test_db.app_maker
    ) as session:
        made = await session.scalar(select(SiteAudit).where(SiteAudit.site_id == UUID(site["id"])))
    assert made is not None
    assert made.id == report.audit_id
