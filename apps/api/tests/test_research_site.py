"""Reading the brand's own website into research (backlog 3.2.1): an owner confirms the
domain, the worker reads robots.txt and the sitemaps, and captures at most 50 of the site's
pages, one at a time, each a web page source. The fake web from test_research_fetch stands in
for DNS and HTTP."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from protego import Protego
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import SiteReadReport, SiteReadRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import SiteReadWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import capture as captures
from mos.research import site as sites
from mos.research.models import ResearchSiteRead
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_outbox_relay import drain
from tests.test_research import brand
from tests.test_research_fetch import FakeWeb

pytestmark = pytest.mark.integration

ROBOTS = (
    "User-agent: *\nDisallow: /private\n"
    "Sitemap: https://example.test/sitemap_index.xml\nSitemap: https://other.test/sitemap.xml\n"
)
INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.test/sitemap-pages.xml</loc></sitemap>
  <sitemap><loc>https://other.test/elsewhere.xml</loc></sitemap>
</sitemapindex>"""
PAGES = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.test/blog/2026/10/monsoon</loc></url>
  <url><loc>https://example.test/about</loc><priority>0.8</priority></url>
  <url><loc>https://www.example.test/products/flights</loc></url>
  <url><loc>https://example.test/private/plans</loc></url>
  <url><loc>https://example.test/brochure.PDF</loc></url>
  <url><loc>https://other.test/page</loc></url>
  <url><LOC> https://example.test/about </LOC></url>
  <url><loc>https://example.test/contact?ref=a&amp;b=1</loc></url>
</urlset>"""
# The reading order: the home page, then the shallowest paths in the sitemap's order.
READ = [
    "https://example.test/",
    "https://example.test/about",
    "https://example.test/contact?ref=a&b=1",
    "https://www.example.test/products/flights",
    "https://example.test/blog/2026/10/monsoon",
]


def page(title: str) -> bytes:
    return f"<html><head><title>{title}</title></head><body><p>{title}.</p></body></html>".encode()


def brand_site(*, sitemap: bool = True) -> FakeWeb:
    web = FakeWeb()
    web.site("example.test", robots=ROBOTS if sitemap else 404)
    web.site("www.example.test", robots=ROBOTS if sitemap else 404)
    if sitemap:
        web.text("example.test", "/sitemap_index.xml", INDEX, "application/xml")
        web.text("example.test", "/sitemap-pages.xml", PAGES, "text/xml; charset=utf-8")
    for host, path, title in (
        ("example.test", "/", "Example Travel"),
        ("example.test", "/about", "About us"),
        ("example.test", "/contact?ref=a&b=1", "Contact"),
        ("www.example.test", "/products/flights", "Flights"),
        ("example.test", "/blog/2026/10/monsoon", "Monsoon offers"),
    ):
        web.text(host, path, page(title), "text/html; charset=utf-8")
    return web


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def ask(
    client: AsyncClient, b: dict[str, str], who: str | None = None, **body: object
) -> httpx.Response:
    return await client.post(
        f"{b['base']}/site-reads",
        json={"domain": "https://www.Example.test/home", "confirm": True, **body},
        headers=auth(who or b["owner"]),
    )


async def read_all(
    test_db: DbHandles, store: S3ObjectStore, web: FakeWeb, b: dict[str, str], read_id: str
) -> list[UUID]:
    """What the SiteRead workflow does, without Temporal."""
    org, fetcher = UUID(b["org"]), web.fetcher()
    ids = await sites.discover(test_db.app_maker, fetcher, org, UUID(read_id))
    for capture_id in ids:
        await captures.capture(test_db.app_maker, store, fetcher, org, capture_id)
    await sites.finish(test_db.app_maker, org, UUID(read_id))
    return ids


# --- pure parts ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "domain"),
    [
        ("example.com", "example.com"),
        ("https://www.Example.co.in/about?x=1", "example.co.in"),
        ("WWW.example.com.", "example.com"),
        ("http://shop.example.com", "shop.example.com"),
        ("bücher.example", "xn--bcher-kva.example"),
    ],
)
def test_the_domain_is_the_host_name_without_www(given: str, domain: str) -> None:
    assert sites.normalize_domain(given) == domain


@pytest.mark.parametrize(
    "given",
    [
        "localhost",
        "10.0.0.8",
        "https://[::1]/",
        "example.com:8080",
        "me@example.com",
        "a b.com",
        "",
    ],
)
def test_anything_but_a_domain_is_refused(given: str) -> None:
    with pytest.raises(ProblemError) as caught:
        sites.normalize_domain(given)
    assert caught.value.code == "invalid_domain"


def test_a_sitemap_is_read_for_its_locations_only() -> None:
    assert sites.sitemap_locations(INDEX) == (
        True,
        ["https://example.test/sitemap-pages.xml", "https://other.test/elsewhere.xml"],
    )
    index, found = sites.sitemap_locations(PAGES)
    assert not index
    assert found[-2:] == ["https://example.test/about", "https://example.test/contact?ref=a&b=1"]
    # Entities are only the five the protocol escapes; nothing is expanded or fetched.
    hostile = b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><urlset><url><loc>&e;</loc></url></urlset>'
    assert sites.sitemap_locations(hostile) == (False, ["&e;"])


def test_the_pages_are_the_home_page_then_the_shallowest_the_robots_allow() -> None:
    _, listed = sites.sitemap_locations(PAGES)
    rules = Protego.parse(ROBOTS)
    assert sites.choose("example.test", listed, rules, 50) == READ
    assert sites.choose("example.test", listed, rules, 2) == READ[:2]
    assert sites.choose("example.test", [], None, 50) == ["https://example.test/"]
    blocked = Protego.parse("User-agent: *\nDisallow: /\n")
    assert sites.choose("example.test", listed, blocked, 50) == []


# --- the API and the worker steps ------------------------------------------------------------


async def test_the_owner_confirms_the_domain_and_its_pages_become_sources(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    asked = await ask(client, b)
    assert asked.status_code == 202, asked.text
    read = asked.json()
    assert (read["domain"], read["status"], read["max_pages"], read["sitemaps"]) == (
        "example.test",
        "requested",
        50,
        [],
    )
    again = await ask(client, b)
    assert again.status_code == 409
    assert again.json()["code"] == "site_read_in_progress"
    assert again.json()["detail"] == {"site_read_id": read["id"]}

    web = brand_site()
    ids = await read_all(test_db, s3_store, web, b, read["id"])
    assert len(ids) == len(READ)
    # robots.txt once per host and capture, the sitemaps once; nothing private or elsewhere.
    fetched = web.paths()
    assert "example.test/private/plans" not in fetched
    assert not any(p.startswith("other.test") for p in fetched)
    assert fetched.count("example.test/sitemap-pages.xml") == 1

    shown = await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(b["owner"]))
    assert shown.status_code == 200, shown.text
    done = shown.json()
    assert done["status"] == "read"
    assert done["sitemaps"] == [
        "https://example.test/sitemap_index.xml",
        "https://example.test/sitemap-pages.xml",
    ]
    # On the site: blog, about, products, private, brochure, contact (other.test is not).
    assert done["pages_listed"] == 6
    assert done["pages"] == {"requested": 0, "captured": 5, "refused": 0, "failed": 0}
    assert [c["url"] for c in done["captures"]] == READ
    assert {c["status"] for c in done["captures"]} == {"captured"}

    sources = (
        await client.get(f"{b['base']}/sources?kind=web_page", headers=auth(b["owner"]))
    ).json()
    assert sorted(s["title"] for s in sources) == [
        "About us",
        "Contact",
        "Example Travel",
        "Flights",
        "Monsoon offers",
    ]
    assert {s["max_grade"] for s in sources} == {"C"}
    listed = (await client.get(f"{b['base']}/site-reads", headers=auth(b["owner"]))).json()
    assert [r["id"] for r in listed] == [read["id"]]

    # Another read may start once this one is done.
    assert (await ask(client, b, max_pages=1)).status_code == 202

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == UUID(read["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert [e.action for e in events] == [
        "research.site_read_requested",
        "research.site_read_started",
        "research.site_read_finished",
    ]
    assert events[0].actor_id == await user_id_of(client, b["owner"])
    assert events[0].data["confirmed"] is True
    assert events[1].data["pages"] == READ


async def test_only_owners_may_read_the_site_and_only_after_confirming(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    org, owner = UUID(b["org"]), await user_id_of(client, b["owner"])
    for role in ("admin", "marketer", "analyst"):
        sub, _ = await add_member(test_db, org, owner, role)
        refused = await ask(client, b, sub)
        assert refused.status_code == 403, role
    unconfirmed = await ask(client, b, confirm=False)
    assert unconfirmed.status_code == 422
    assert unconfirmed.json()["code"] == "confirmation_required"
    bad = await ask(client, b, domain="http://10.0.0.8/")
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_domain")
    assert (await ask(client, b, max_pages=51)).status_code == 422

    read = (await ask(client, b)).json()
    viewer, _ = await add_member(test_db, org, owner, "viewer")
    assert (
        await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(viewer))
    ).status_code == 200
    other = await brand(client)
    elsewhere = await client.get(
        f"{other['base']}/site-reads/{read['id']}", headers=auth(other["owner"])
    )
    assert elsewhere.status_code == 404
    assert (
        await client.get(f"{other['base']}/site-reads", headers=auth(other["owner"]))
    ).json() == []


async def test_without_a_sitemap_only_the_home_page_is_read(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    read = (await ask(client, b)).json()
    web = brand_site(sitemap=False)
    ids = await read_all(test_db, s3_store, web, b, read["id"])
    assert len(ids) == 1
    done = (
        await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(b["owner"]))
    ).json()
    assert (done["status"], done["sitemaps"], done["pages_listed"]) == ("read", [], 0)
    assert [c["url"] for c in done["captures"]] == ["https://example.test/"]
    assert "example.test/sitemap.xml" in web.paths()


async def test_a_site_that_cannot_be_read_fails_with_the_reason(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    read = (await ask(client, b, domain="nowhere.test")).json()
    web = brand_site()
    ids = await sites.discover(test_db.app_maker, web.fetcher(), UUID(b["org"]), UUID(read["id"]))
    assert ids == []
    done = (
        await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(b["owner"]))
    ).json()
    assert (done["status"], done["reason"], done["detail"]) == (
        "failed",
        "unknown_host",
        "nowhere.test",
    )
    assert done["finished_at"] is not None


async def test_a_page_someone_is_capturing_already_is_left_to_that_capture(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    waiting = await client.post(
        f"{b['base']}/captures", json={"url": READ[1]}, headers=auth(b["owner"])
    )
    assert waiting.status_code == 202
    read = (await ask(client, b, max_pages=3)).json()
    ids = await read_all(test_db, s3_store, brand_site(), b, read["id"])
    done = (
        await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(b["owner"]))
    ).json()
    assert len(ids) == 2
    assert [c["url"] for c in done["captures"]] == [READ[0], READ[2]]


async def test_the_database_keeps_a_read_consistent(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    read = (await ask(client, b)).json()
    ctx = OrgContext(UUID(b["org"]), "system", None)
    for statement in (
        "UPDATE research_site_read SET status = 'read' WHERE id = :id",
        "UPDATE research_site_read SET status = 'failed', finished_at = now() WHERE id = :id",
        "UPDATE research_site_read SET max_pages = 51 WHERE id = :id",
        "DELETE FROM research_site_read WHERE id = :id",
    ):
        with pytest.raises((IntegrityError, DBAPIError)):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": read["id"]})
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(ResearchSiteRead, UUID(read["id"]))
        assert row is not None
        assert row.status == "requested"


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
def web() -> FakeWeb:
    return brand_site()


@pytest.fixture
async def workers(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    web: FakeWeb,
) -> AsyncIterator[None]:
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, fetcher=web.fetcher()
    )
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_the_relay_starts_the_read_and_every_page_is_read_in_turn(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    relay_maker: async_sessionmaker[AsyncSession],
    web: FakeWeb,
) -> None:
    await drain(relay_maker)
    b = await brand(client)
    read = (await ask(client, b, max_pages=3)).json()
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    try:
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = SiteReadRequest(org_id=UUID(b["org"]), site_read_id=UUID(read["id"]))
        handle = temporal_client.get_workflow_handle_for(SiteReadWorkflow.run, request.workflow_id)
        report: SiteReadReport = await asyncio.wait_for(handle.result(), timeout=90)
    finally:
        await redis.delete(stream_key(UUID(b["org"])))
        await redis.aclose()
    assert (report.status, report.reason) == ("read", None)
    done = (
        await client.get(f"{b['base']}/site-reads/{read['id']}", headers=auth(b["owner"]))
    ).json()
    assert done["pages"]["captured"] == 3
    pages = [p for p in web.paths() if not p.endswith((".txt", ".xml"))]
    assert pages == ["example.test/", "example.test/about", "example.test/contact?ref=a&b=1"]


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_a_site_whose_robots_txt_cannot_be_reached_is_retried_then_failed(
    client: AsyncClient, temporal_client: Client, settings: Settings, web: FakeWeb
) -> None:
    calls = 0

    def down(_r: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    web.site("down.test", robots=None)
    web.answer("down.test", "/robots.txt", down)
    b = await brand(client)
    read = (await ask(client, b, domain="down.test")).json()
    request = SiteReadRequest(
        org_id=UUID(b["org"]),
        site_read_id=UUID(read["id"]),
        retry_seconds=1,
        attempts=2,
        pause_seconds=0,
    )
    report = await asyncio.wait_for(
        temporal_client.execute_workflow(
            SiteReadWorkflow.run,
            request,
            id=f"{request.workflow_id}:{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
            execution_timeout=timedelta(minutes=5),
        ),
        timeout=60,
    )
    assert (report.status, report.reason) == ("failed", "robots_unreachable")
    assert calls == 2
