"""Scanning the brand's own website for its profile (backlog 1.4.7): what one page says, the
child process, a scan of a read with its style sheet, a refresh that tells what changed,
and the routes, which stay in their organization. FakeWeb from test_research_fetch stands
in for DNS and HTTP."""

import asyncio
import io
import json
import os
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.creative import assets, site_media
from mos.creative.models import AssetLicense, AssetVersion
from mos.knowledge.documents import UploadLimits
from mos.model_gateway.media import build_media_gateway
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.site_media import BrandScanMediaReport, BrandScanMediaWorkflow
from mos.orchestration.types import BrandScanReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import BrandScanWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.research import badges, brand_facts, scan_pictures
from mos.research import brand_scan as scans
from mos.research.fetch import FetchUnavailableError
from mos.research.models import BrandScan, BrandScanPicture
from tests.conftest import DbHandles
from tests.doubles import EICAR, ScriptedScanner
from tests.helpers import add_member, auth, user_id_of
from tests.test_outbox_relay import drain
from tests.test_research import brand
from tests.test_research_fetch import FakeWeb
from tests.test_site_audit import HOST, ROBOTS, client, read_site, sitemap

__all__ = ["client"]
PAGE = "text/html; charset=utf-8"


def home(
    *,
    tagline: str = "Fly for less",
    color: str = "#E4002B",
    products: str = "",
    logo: str = "/logo.png",
) -> bytes:
    organization = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Organization",
                "name": "Example Travel",
                "logo": {"@type": "ImageObject", "url": f"https://{HOST}{logo}"},
                "sameAs": ["https://www.instagram.com/exampletravel/"],
            }
        ],
    }
    return f"""<html><head><title>Example Travel | Flights</title>
<meta name="description" content="Cheap flights and hotels.">
<meta property="og:site_name" content="Example Travel">
<meta property="og:image" content="/share.jpg">
<meta name="theme-color" content="{color}">
<link rel="stylesheet" href="/site.css">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;700&family=Open+Sans">
<link rel="apple-touch-icon" href="/touch.png">
<style>h1 {{ color: {color}; font-family: 'Poppins', sans-serif; }}
body {{ background: #fff; }}</style>
<script type="application/ld+json">{json.dumps(organization)}</script>
{products}
</head><body><svg><title>not a title</title></svg>
<h1>{tagline}</h1><img src="/img/beach.jpg" alt="A beach"><img src="/pixel.gif" width="1">
<img class="site-logo" src="{logo}"><a href="https://facebook.com/exampletravel">fb</a>
<a href="https://www.facebook.com/sharer/sharer.php?u=x">share</a>
<p style="color: rgb(0, 82, 155)">Text.</p></body></html>""".encode()


def product(name: str, price: str, path: str) -> str:
    item = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "url": f"https://{HOST}{path}",
        "image": [f"https://{HOST}{path}.jpg"],
        "offers": {"@type": "Offer", "price": price, "priceCurrency": "INR"},
    }
    return f'<script type="application/ld+json">{json.dumps(item)}</script>'


CSS = b"""
:root { --brand: #00529B; }
.button { background-color: #00529b; color: #FFFFFF; font-family: "Brandon Text", Arial; }
.link { color: #00529b; } .muted { color: #777777; } .ghost { color: rgba(1, 2, 3, 0.1); }
"""


def site(page: bytes) -> FakeWeb:
    web = FakeWeb()
    web.site(HOST, robots=ROBOTS)
    web.site(f"www.{HOST}", robots=ROBOTS)
    web.text(HOST, "/sitemap.xml", sitemap("/", "/goa"), "text/xml")
    web.text(HOST, "/", page, PAGE)
    web.text(
        HOST,
        "/goa",
        f"<html><head><title>Goa</title>{product('Goa trip', '24999', '/goa')}</head>"
        "<body><p>Goa.</p></body></html>".encode(),
        PAGE,
    )
    web.text(HOST, "/site.css", CSS, "text/css")
    return web


# --- one page -------------------------------------------------------------------------------


def test_what_one_page_says() -> None:
    facts = brand_facts.parse(
        home(products=product("Kerala", "18500.50", "/kerala")), f"https://{HOST}/", "html"
    )
    assert facts["site_names"] == ["Example Travel"]
    assert facts["titles"] == ["Example Travel | Flights"]
    assert facts["headings"] == ["Fly for less"]
    assert facts["theme_colors"] == ["#e4002b"]
    assert facts["colors"]["#e4002b"] == 1
    assert facts["colors"]["#00529b"] == 1
    assert facts["fonts"] == {"Poppins": 4, "Open Sans": 3}
    assert facts["stylesheets"][0] == f"https://{HOST}/site.css"
    assert [(x["url"].rsplit("/", 1)[1], x["kind"]) for x in facts["logos"]] == [
        ("touch.png", "touch_icon"),
        ("logo.png", "jsonld"),
    ]
    # The logo and the tracking pixel are not images; the share image is.
    assert [x["url"].rsplit("/", 1)[1] for x in facts["images"]] == ["share.jpg", "beach.jpg"]
    assert facts["socials"] == {
        "instagram": "https://www.instagram.com/exampletravel/",
        "facebook": "https://facebook.com/exampletravel",
    }
    (made,) = facts["products"]
    assert (made["name"], made["price"], made["currency"]) == ("Kerala", "18500.50", "INR")


def test_colors_and_fonts_of_a_style_sheet() -> None:
    facts = brand_facts.parse(CSS, f"https://{HOST}/site.css", "css")
    # Mostly transparent colours are left out; generic fonts too.
    assert facts["colors"] == {"#00529b": 3, "#ffffff": 1, "#777777": 1}
    assert facts["fonts"] == {"Brandon Text": 1}


def test_a_product_page_without_structured_data() -> None:
    page = b"""<html><head><meta property="og:type" content="product">
<meta property="og:title" content="Ladakh trip"><meta property="og:image" content="/l.jpg">
<meta property="product:price:amount" content="31000">
<meta property="product:price:currency" content="inr">
</head><body>x</body></html>"""
    (made,) = brand_facts.parse(page, f"https://{HOST}/ladakh", "html")["products"]
    assert (made["name"], made["price"], made["currency"]) == ("Ladakh trip", "31000", "INR")
    assert made["image"] == f"https://{HOST}/l.jpg"


def test_languages_business_kind_and_countries() -> None:
    page = b"""<html lang="en-IN"><head>
<link rel="alternate" hreflang="hi-IN" href="/hi">
<link rel="alternate" hreflang="x-default" href="/">
<script type="application/ld+json">{"@graph": [{"@type": "WebSite", "name": "x"},
 {"@type": ["TravelAgency", "Organization"], "name": "Trips",
  "address": {"@type": "PostalAddress", "addressCountry": "in"},
  "areaServed": [{"@type": "Country", "name": "AE"}, "Ladakh", "QAT"]}]}</script>
</head><body><a href="https://wa.me/919999999999">Chat</a>
<a href="https://apps.apple.com/in/app/trips/id1">iPhone app</a>
<a href="https://play.google.com/store/apps/details?id=trips">Android app</a></body></html>"""
    facts = brand_facts.parse(page, f"https://{HOST}/", "html")
    assert facts["languages"] == ["en", "hi"]
    # Organization is a business type; WebSite only describes the page.
    assert facts["kinds"] == ["TravelAgency", "Organization"]
    assert facts["countries"] == ["IN", "AE"]
    assert set(facts["socials"]) == {"whatsapp", "app_store", "google_play"}
    read = brand_facts._from_json(facts)
    assert (read.languages, read.kinds, read.countries) == (
        ["en", "hi"],
        facts["kinds"],
        ["IN", "AE"],
    )


def test_untrusted_languages_kinds_and_countries_are_dropped() -> None:
    read = brand_facts._from_json(
        {"languages": ["en", "e1", "<b>"], "kinds": ["Bakery", "a b"], "countries": ["in", "1"]}
    )
    assert (read.languages, read.kinds, read.countries) == (["en"], ["Bakery"], ["IN"])


def test_broken_structured_data_is_skipped() -> None:
    page = b'<html><head><script type="application/ld+json">{"@type": "Product", </script>'
    assert brand_facts.parse(page, f"https://{HOST}/", "html")["products"] == []


async def test_a_page_is_read_in_a_child_process() -> None:
    facts = await brand_facts.read(home(), f"https://{HOST}/")
    assert facts.headings == ["Fly for less"]
    assert facts.theme_colors == ["#e4002b"]


# --- what a scan found and what changed (pure) -----------------------------------------------


def test_greys_are_kept_apart_from_brand_colours() -> None:
    assert scans.is_neutral("#777777")
    assert scans.is_neutral("#fefefe")
    assert not scans.is_neutral("#e4002b")


def test_what_changed_between_two_scans() -> None:
    before = {
        "tagline": {"text": "Fly for less", "page": "/"},
        "colors": [{"hex": "#e4002b", "uses": 1, "role": "theme"}],
        "products": [{"key": "/goa", "name": "Goa", "price_minor": 100, "currency": "INR"}],
    }
    after = {
        "tagline": {"text": "Fly smarter", "page": "/"},
        "colors": [{"hex": "#00529b", "uses": 1, "role": "theme"}],
        "products": [{"key": "/goa", "name": "Goa", "price_minor": 90, "currency": "INR"}],
    }
    changes = scans.compare(before, after)
    assert changes["tagline"] == {"before": "Fly for less", "after": "Fly smarter"}
    assert [c["hex"] for c in changes["colors"]["added"]] == ["#00529b"]
    assert [c["hex"] for c in changes["colors"]["removed"]] == ["#e4002b"]
    assert changes["products"]["changed"][0]["after"]["price_minor"] == 90
    assert scans.compare(after, after) == {}


# --- a scan of a read ---------------------------------------------------------------------------


async def scan_of(
    client: AsyncClient, test_db: DbHandles, store: S3ObjectStore, b: dict[str, str], web: FakeWeb
) -> BrandScan:
    read_id = await read_site(client, test_db, store, b, web)
    made = await scans.scan(test_db.app_maker, store, web.fetcher(), UUID(b["org"]), read_id)
    assert made is not None
    return made


async def latest(client: AsyncClient, b: dict[str, str]) -> dict[str, Any]:
    r = await client.get(
        f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/brand-scans/latest", headers=auth(b["owner"])
    )
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def test_a_scan_finds_the_brand_and_a_refresh_tells_what_changed(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    assert (await latest(client, b)) is None
    first = await scan_of(client, test_db, s3_store, b, site(home()))
    assert (first.status, first.pages_scanned, first.changes) == ("scanned", 2, None)
    shown = await latest(client, b)
    found = shown["found"]
    assert found["name"]["text"] == "Example Travel"
    assert found["tagline"] == {"text": "Fly for less", "page": f"https://{HOST}/"}
    assert found["description"]["text"] == "Cheap flights and hotels."
    # The theme colour first, then the style sheet's blue; white and grey apart.
    assert [(c["hex"], c["role"]) for c in found["colors"]] == [
        ("#e4002b", "theme"),
        ("#00529b", "brand"),
        ("#ffffff", "neutral"),
        ("#777777", "neutral"),
    ]
    assert [f["family"] for f in found["fonts"]] == ["Poppins", "Open Sans", "Brandon Text"]
    assert found["logos"][0]["url"] == f"https://{HOST}/logo.png"
    assert [i["alt"] for i in found["images"]] == [None, "A beach"]
    (goa,) = found["products"]
    assert (goa["name"], goa["price_minor"], goa["currency"]) == ("Goa trip", 2_499_900, "INR")
    assert goa["page"] == f"https://{HOST}/goa"
    assert [s["platform"] for s in found["socials"]] == ["facebook", "instagram"]
    assert found["stylesheets_read"] == 1
    assert shown["changes"] is None

    # The site changed: a new tagline, colour, logo and product.
    changed = home(
        tagline="Fly smarter",
        color="#0a7d3b",
        logo="/new-logo.png",
        products=product("Kerala", "18500", "/kerala"),
    )
    second = await scan_of(client, test_db, s3_store, b, site(changed))
    assert second.previous_scan_id == first.id
    shown = await latest(client, b)
    assert shown["id"] == str(second.id)
    changes = shown["changes"]
    assert changes["tagline"] == {"before": "Fly for less", "after": "Fly smarter"}
    assert [c["hex"] for c in changes["colors_added"]] == ["#0a7d3b"]
    assert [c["hex"] for c in changes["colors_removed"]] == ["#e4002b"]
    assert {x["url"] for x in changes["logos_added"]} == {f"https://{HOST}/new-logo.png"}
    assert [p["name"] for p in changes["products_added"]] == ["Kerala"]
    assert changes["products_removed"] == []
    assert changes["fonts_added"] == []

    # Scanned again, the same read gives the same scan.
    again = await scans.scan(test_db.app_maker, s3_store, None, UUID(b["org"]), second.site_read_id)
    assert again is not None
    assert again.id == second.id
    listed = await client.get(
        f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/brand-scans", headers=auth(b["owner"])
    )
    assert [s["id"] for s in listed.json()] == [str(second.id), str(first.id)]

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "research.brand_scan_finished")
                .order_by(AuditEvent.seq)
            )
        )
        assert [e.entity_id for e in events] == [first.id, second.id]
        assert events[1].data["changed"] == ["colors", "logos", "products", "tagline"]
    # What it found is kept as it was found.
    with pytest.raises(DBAPIError):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                update(BrandScan).values(found={}).where(BrandScan.id == first.id)
            )


async def test_a_scan_without_readable_pages_fails_and_is_not_compared(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await scan_of(client, test_db, s3_store, b, site(home()))
    web = site(home())
    web.text(HOST, "/", b"<html><body></body></html>", PAGE)
    web.text(HOST, "/goa", b"<html><body></body></html>", PAGE)
    failed = await scan_of(client, test_db, s3_store, b, web)
    assert (failed.status, failed.reason, failed.changes) == ("failed", "no_pages", None)
    assert (await latest(client, b))["found"]["colors"] == []


async def test_scans_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a = await brand(client)
    b = await brand(client)
    made = await scan_of(client, test_db, s3_store, a, site(home()))
    path = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/brand-scans"
    assert (await client.get(f"{path}/{made.id}", headers=auth(b["owner"]))).status_code == 404
    assert (await client.get(f"{path}/latest", headers=auth(b["owner"]))).json() is None
    # A's own id under A's org, but B's token: refused.
    a_path = f"/api/v1/orgs/{a['org']}/brands/{a['brand']}/brand-scans/{made.id}"
    assert (await client.get(a_path, headers=auth(b["owner"]))).status_code in (403, 404)


# --- keeping what was found ---------------------------------------------------------------------


async def keep(
    client: AsyncClient, b: dict[str, str], scan_id: UUID, body: dict[str, Any], sub: str = ""
) -> Any:
    return await client.post(
        f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/brand-scans/{scan_id}/keep",
        json=body,
        headers=auth(sub or b["owner"]),
    )


async def test_a_person_keeps_colours_fonts_logos_and_products(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    made = await scan_of(client, test_db, s3_store, b, site(home()))
    base = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"
    kept = await keep(
        client,
        b,
        made.id,
        {
            "colors": ["#E4002B", "#00529b"],
            "fonts": ["Poppins"],
            "logos": [f"https://{HOST}/logo.png"],
            "products": [f"https://{HOST}/goa"],
        },
    )
    assert kept.status_code == 200, kept.text
    answer = kept.json()
    assert answer["sections"] == ["color_palettes", "typography", "logos"]
    assert (answer["products_added"], answer["products_updated"]) == (1, 0)
    assert answer["scan"]["applied"]["colors"] == ["#e4002b", "#00529b"]
    assert answer["scan"]["applied_at"] is not None

    guidelines = (await client.get(f"{base}/guidelines", headers=auth(b["owner"]))).json()
    text = json.dumps(guidelines)
    assert "#e4002b (the site's theme colour)" in text
    assert "Poppins" in text
    assert f"https://{HOST}/logo.png" in text
    products = (await client.get(f"{base}/products", headers=auth(b["owner"]))).json()
    assert [(p["sku"], p["name"], p["price_minor"], p["currency"]) for p in products] == [
        ("web-goa", "Goa trip", 2_499_900, "INR")
    ]

    # After a refresh the price changed: keeping it again updates the product.
    web = site(home())
    web.text(
        HOST,
        "/goa",
        f"<html><head><title>Goa</title>{product('Goa trip', '21999', '/goa')}</head>"
        "<body><p>Goa.</p></body></html>".encode(),
        PAGE,
    )
    second = await scan_of(client, test_db, s3_store, b, web)
    again = await keep(client, b, second.id, {"products": [f"https://{HOST}/goa"]})
    assert (again.json()["products_added"], again.json()["products_updated"]) == (0, 1)
    products = (await client.get(f"{base}/products", headers=auth(b["owner"]))).json()
    assert [p["price_minor"] for p in products] == [2_199_900]

    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.action.in_(
                        ["research.brand_scan_kept", "product.created", "product.updated"]
                    )
                )
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "product.created",
        "research.brand_scan_kept",
        "product.updated",
        "research.brand_scan_kept",
    ]


async def test_keeping_only_what_the_scan_found_and_only_with_permission(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    made = await scan_of(client, test_db, s3_store, b, site(home()))
    unknown = await keep(client, b, made.id, {"colors": ["#123456"]})
    assert (unknown.status_code, unknown.json()["code"]) == (422, "not_in_scan")
    empty = await keep(client, b, made.id, {})
    assert (empty.status_code, empty.json()["code"]) == (422, "nothing_picked")
    owner = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner, "viewer")
    assert (await keep(client, b, made.id, {"fonts": ["Poppins"]}, viewer)).status_code == 403
    other = await brand(client)
    assert (await keep(client, other, made.id, {"fonts": ["Poppins"]})).status_code == 404


# --- pictures into the media library ----------------------------------------------------------


def png(color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(out, "PNG")
    return out.getvalue()


async def test_kept_pictures_are_copied_into_the_media_library(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)), "image/png")
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    # The share image is not served: it is listed as refused.
    made = await scan_of(client, test_db, s3_store, b, web)
    kept = await keep(
        client,
        b,
        made.id,
        {
            "logos": [f"https://{HOST}/logo.png"],
            "images": [f"https://{HOST}/share.jpg", f"https://{HOST}/img/beach.jpg"],
            "pictures_owned": True,
        },
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["pictures"] == 3
    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        (event,) = list(
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == scans.MEDIA_REQUESTED)
            )
        )
    assert event.entity_id == made.id

    done = await site_media.fetch(
        test_db.app_maker, s3_store, web.fetcher(), UUID(b["org"]), made.id
    )
    assert (len(done.version_ids), done.refused) == (2, 1)
    for version_id in done.version_ids:
        await assets.verify(
            test_db.app_maker,
            ctx,
            s3_store,
            ScriptedScanner(),
            UploadLimits(5_000_000, 600),
            UUID(b["brand"]),
            version_id,
        )
    # Run again, nothing is fetched twice.
    again = await site_media.fetch(
        test_db.app_maker, s3_store, web.fetcher(), UUID(b["org"]), made.id
    )
    assert (again.version_ids, again.refused) == ([], 0)

    base = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"
    library = (await client.get(f"{base}/assets", headers=auth(b["owner"]))).json()
    shown = sorted((a["kind"], a["title"], a["tags"]) for a in library)
    assert shown == [("image", "A beach", ["website"]), ("logo", "logo.png", ["website"])]
    async with tenant_session(ctx, test_db.app_maker) as session:
        versions = list(
            await session.scalars(
                select(AssetVersion).where(AssetVersion.brand_id == UUID(b["brand"]))
            )
        )
        assert sorted(v.status for v in versions) == ["stored", "stored"]
        assert {v.origin for v in versions} == {"uploaded"}
        owned = list(await session.scalars(select(AssetLicense.basis)))
        assert owned == ["owned", "owned"]
        scan = await session.get(BrandScan, made.id)
        assert scan is not None
        media = {m["url"].rsplit("/", 1)[1]: m for m in scan.applied["media"]}
    assert media["share.jpg"]["status"] == "refused"
    assert media["beach.jpg"]["status"] == "copied"
    assert media["logo.png"]["kind"] == "logo"

    # Pictures someone did not say they own get no licence.
    other = await brand(client)
    web2 = site(home())
    web2.text(HOST, "/img/beach.jpg", png((1, 2, 3)), "image/png")
    second = await scan_of(client, test_db, s3_store, other, web2)
    await keep(client, other, second.id, {"images": [f"https://{HOST}/img/beach.jpg"]})
    await site_media.fetch(
        test_db.app_maker, s3_store, web2.fetcher(), UUID(other["org"]), second.id
    )
    async with tenant_session(
        OrgContext(UUID(other["org"]), "system", None), test_db.app_maker
    ) as session:
        assert list(await session.scalars(select(AssetLicense.id))) == []


# --- our own copies for setup ----------------------------------------------------------------


async def test_found_pictures_are_copied_for_setup_and_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)), "image/png")
    # Says it is a JPEG, but is a web page: not kept.
    web.text(HOST, "/img/beach.jpg", b"<html>not a picture</html>", "image/jpeg")
    # The touch icon is served as SVG, which is never kept; the share image is not served.
    web.text(HOST, "/touch.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml")
    made = await scan_of(client, test_db, s3_store, b, web)
    org = UUID(b["org"])
    assert (
        await scan_pictures.copy(
            test_db.app_maker, s3_store, web.fetcher(), org, made.id, scanner=ScriptedScanner()
        )
        == 1
    )
    # Run again, nothing is fetched twice.
    again = web.fetcher()
    assert (
        await scan_pictures.copy(
            test_db.app_maker, s3_store, again, org, made.id, scanner=ScriptedScanner()
        )
        == 0
    )

    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        rows = {
            r.url.rsplit("/", 1)[1]: r
            for r in await session.scalars(
                select(BrandScanPicture).where(BrandScanPicture.brand_scan_id == made.id)
            )
        }
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "research.brand_scan_pictures_copied")
                .order_by(AuditEvent.seq)
            )
        )
    assert rows["logo.png"].status == "stored"
    assert rows["logo.png"].media_type == "image/png"
    assert (rows["beach.jpg"].status, rows["beach.jpg"].reason) == ("refused", "not_a_picture")
    assert (rows["touch.png"].status, rows["touch.png"].reason) == ("refused", "unsupported_type")
    assert rows["share.jpg"].status == "refused"
    assert [e.data["stored"] for e in events] == [1]
    stored = rows["logo.png"].storage_key
    assert stored is not None
    assert await s3_store.read(stored, 1_000_000) == png((228, 0, 43))

    shown = (await latest(client, b))["picture_links"]
    assert list(shown) == [f"https://{HOST}/logo.png"]
    assert stored in shown[f"https://{HOST}/logo.png"]

    # Another organization sees neither the scan nor its copies.
    other = await brand(client)
    path = f"/api/v1/orgs/{other['org']}/brands/{other['brand']}/brand-scans"
    assert (await client.get(f"{path}/{made.id}", headers=auth(other["owner"]))).status_code == 404
    async with tenant_session(
        OrgContext(UUID(other["org"]), "system", None), test_db.app_maker
    ) as session:
        assert list(await session.scalars(select(BrandScanPicture.id))) == []


async def test_found_pictures_pass_the_malware_scanner_before_they_are_kept(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """A picture copied from the site is malware-scanned like an upload: one the scanner flags
    is not kept, and with the scanner down or missing nothing is kept (fail closed); those
    pictures are shown from the site as before."""
    b = await brand(client)
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)) + EICAR, "image/png")
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    made = await scan_of(client, test_db, s3_store, b, web)
    org = UUID(b["org"])
    down = ScriptedScanner()
    down.down = True
    copied = await scan_pictures.copy(
        test_db.app_maker, s3_store, web.fetcher(), org, made.id, scanner=down
    )
    assert copied == 0
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        rows = {
            r.url.rsplit("/", 1)[1]: r
            for r in await session.scalars(
                select(BrandScanPicture).where(BrandScanPicture.brand_scan_id == made.id)
            )
        }
    for name in ("logo.png", "beach.jpg"):
        assert (rows[name].status, rows[name].reason) == ("refused", "scan_unavailable")
        assert rows[name].storage_key is None

    again = await scan_of(client, test_db, s3_store, b, web)
    copied = await scan_pictures.copy(
        test_db.app_maker, s3_store, web.fetcher(), org, again.id, scanner=ScriptedScanner()
    )
    assert copied == 1
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        rows = {
            r.url.rsplit("/", 1)[1]: r
            for r in await session.scalars(
                select(BrandScanPicture).where(BrandScanPicture.brand_scan_id == again.id)
            )
        }
    assert (rows["logo.png"].status, rows["logo.png"].reason) == ("refused", "malware_detected")
    assert rows["logo.png"].storage_key is None
    assert rows["beach.jpg"].status == "stored"
    shown = (await latest(client, b))["picture_links"]
    assert list(shown) == [f"https://{HOST}/img/beach.jpg"]

    third = await scan_of(client, test_db, s3_store, b, web)
    copied = await scan_pictures.copy(
        test_db.app_maker, s3_store, web.fetcher(), org, third.id, scanner=None
    )
    assert copied == 0


async def test_the_top_bar_shows_the_kept_logo_else_the_scanned_one(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    path = f"/api/v1/orgs/{b['org']}/brands/{b['brand']}/logo"

    async def shown() -> Any:
        r = await client.get(path, headers=auth(b["owner"]))
        assert r.status_code == 200, r.text
        return r.json()

    assert await shown() is None
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)), "image/png")
    made = await scan_of(client, test_db, s3_store, b, web)
    # Scanned, but not copied yet: still none.
    assert await shown() is None
    org = UUID(b["org"])
    await scan_pictures.copy(
        test_db.app_maker, s3_store, web.fetcher(), org, made.id, scanner=ScriptedScanner()
    )
    first = await shown()
    assert first["source"] == "website"
    assert "/research/brand-scans/" in first["url"]

    # Kept into the media library and checked: the kept logo wins.
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    await keep(client, b, made.id, {"logos": [f"https://{HOST}/logo.png"]})
    done = await site_media.fetch(test_db.app_maker, s3_store, web.fetcher(), org, made.id)
    ctx = OrgContext(org, "system", None)
    for version_id in done.version_ids:
        await assets.verify(
            test_db.app_maker,
            ctx,
            s3_store,
            ScriptedScanner(),
            UploadLimits(5_000_000, 600),
            UUID(b["brand"]),
            version_id,
        )
    kept = await shown()
    assert kept["source"] == "library"

    # Another organization's member cannot read it.
    other = await brand(client)
    assert (await client.get(path, headers=auth(other["owner"]))).status_code in (403, 404)


def test_pictures_written_with_escaped_slashes_get_the_address_a_browser_loads() -> None:
    # A real site writes its pictures like this (a JSON-style escape left in the page). A
    # browser loads them from the other host. Read as a path of the site itself, the address
    # answers with a web page, so setup showed "Can't show this one" for most photos.
    page = rb"""<html><head><title>About</title>
<link rel="apple-touch-icon" href="\/\/cdn.example.test/static/touch.png"></head><body>
<img src="\/\/cdn.example.test/api/static/1/team.jpg" alt="Our team">
<img data-src="\/\/cdn.example.test/api/static/1/office.png?v=2">
<img class="logo" src="\/\/cdn.example.test/api/static/1/brand.png">
<img src="img\beach.jpg"><img src="/img/hill.jpg"></body></html>"""
    facts = brand_facts.parse(page, f"https://{HOST}/about/us", "html")
    assert [x["url"] for x in facts["images"]] == [
        "https://cdn.example.test/api/static/1/team.jpg",
        "https://cdn.example.test/api/static/1/office.png?v=2",
        f"https://{HOST}/about/img/beach.jpg",
        f"https://{HOST}/img/hill.jpg",
    ]
    assert facts["logos"] == [
        {"url": "https://cdn.example.test/static/touch.png", "kind": "touch_icon"},
        {"url": "https://cdn.example.test/api/static/1/brand.png", "kind": "img"},
    ]


FOOTER = b"""<html><head><title>About</title><meta property="og:image" content="/facebook.png">
</head><body><img src="/img/team.jpg" alt="Our team">
<img src="/img/fast.png" width="70px"><img src="/img/safe.png" height="60">
<img src="/img/plane.webp" width="32" height="32" alt="">
<a href="https://apps.apple.com/in/app/example/id1"><img src="/b2a/dl-1.png" width="155"></a>
<a href="https://play.google.com/store/apps/details?id=a"><img src="/b2a/google-play.png"></a>
<a href="https://www.instagram.com/exampletravel/"><img src="/b2a/instagram.png"></a>
<img src="/b2a/twitter-black.png"><img src="/b2a/s1.png" alt="Follow us on Facebook">
<img src="/b2a/linkedin-logo.png"><img src="/img/brand-logo.png" width="40">
<img src="/img/office.png" width="1200" height="80"><img src="/img/wide.jpg" width="100%">
<img src="/img/shape.jpg" width="16" height="9"></body></html>"""


def test_store_badges_and_icons_are_neither_photos_nor_logos() -> None:
    facts = brand_facts.parse(FOOTER, f"https://{HOST}/about", "html")
    assert [urlsplit(x["url"]).path for x in facts["images"]] == [
        "/facebook.png",  # the share image made for Facebook
        "/img/team.jpg",
        "/img/office.png",
        "/img/wide.jpg",
        "/img/shape.jpg",
    ]
    assert [urlsplit(x["url"]).path for x in facts["logos"]] == ["/img/brand-logo.png"]
    assert facts["socials"]["google_play"].startswith("https://play.google.com/")


@pytest.mark.parametrize(
    ("name", "alt"),
    [
        ("appstore.png", None),
        ("AppStoreBadge.webp", None),
        ("download-on-the-app-store.png", ""),
        ("google-play-badge_en.png", None),
        ("Get%20it%20on%20Google%20Play.png", None),
        ("twitter-black.png", None),
        ("facebook@2x.png", None),
        ("fb-icon-32x32.png", None),
        ("LinkedIn.png", None),
        ("a81f.png", "WhatsApp"),
        ("a81f.png", "Find us on YouTube"),
    ],
)
def test_a_badge_is_told_by_its_name_or_alt_text(name: str, alt: str | None) -> None:
    assert badges.names_a_badge(f"https://{HOST}/img/{name}", alt)


@pytest.mark.parametrize(
    ("name", "alt"),
    [
        ("WhatsApp%20Image%202026-12-22%20at%2010.32.11.jpeg", None),
        ("WhatsApp%20Image%202026-12-22.png", None),
        ("instagram-1.jpg", "Instagram"),
        ("instagram-feed-beach.png", None),
        ("youtube-studio-tour.png", None),
        ("priya-on-linkedin.png", None),
        ("store.png", "Our store"),
        ("download.png", None),
        ("icon.png", None),
        ("123.png", None),
        ("beach.png", "Our photo of the month on Instagram"),
        ("", None),
    ],
)
def test_a_photo_is_not_taken_for_a_badge(name: str, alt: str | None) -> None:
    assert not badges.names_a_badge(f"https://{HOST}/img/{name}", alt)


@pytest.mark.parametrize(
    ("width", "height", "icon"),
    [
        ("30", "30", True),
        ("70px", "", True),
        ("", " 60 PX ", True),
        ("96", "96", True),
        ("20", "20", True),
        ("97", "", False),
        ("1200", "80", False),
        ("", "", False),
        ("100%", "auto", False),
        ("16", "9", False),
        ("99999999999999999999", "", False),
    ],
)
def test_icon_size_is_what_the_page_declares(width: str, height: str, icon: bool) -> None:
    assert badges.is_icon_size(width, height) is icon


def test_a_picture_in_a_store_link_is_a_badge_unless_large_or_a_photo() -> None:
    store = "https://play.google.com/store/apps/details?id=a"
    badge = f"https://{HOST}/img/1.png"
    assert badges.is_store_badge(store, badge, "155")
    assert badges.is_store_badge(store, badge, "")
    assert not badges.is_store_badge(store, badge, "640")
    assert not badges.is_store_badge(store, f"https://{HOST}/img/phone.jpg", "")
    assert not badges.is_store_badge(f"https://{HOST}/apps", badge, "155")
    assert not badges.is_store_badge("", badge, "155")


def test_a_link_ends_where_it_is_closed() -> None:
    page = b"""<a href="https://apps.apple.com/app/id1"><img src="/a.png"></a><img src="/b.png">
<a href="https://apps.apple.com/app/id1">App<a><img src="/c.png">"""
    facts = brand_facts.parse(page, f"https://{HOST}/", "html")
    assert [urlsplit(x["url"]).path for x in facts["images"]] == ["/b.png", "/c.png"]


def test_an_earlier_scan_no_longer_offers_its_badges() -> None:
    at = f"https://{HOST}"
    stored: dict[str, Any] = {
        "logos": [
            {"url": f"{at}/logo.png", "kind": "img", "page": at},
            {"url": f"{at}/facebook-logo.png", "kind": "img", "page": at},
            {"url": f"{at}/twitter.png", "kind": "touch_icon", "page": at},
        ],
        "images": [
            {"url": f"{at}/team.png", "alt": None, "page": at},
            {"url": f"{at}/appstore.png", "alt": None, "page": at},
            {"url": f"{at}/9f.png", "alt": "Instagram", "page": at},
            # Stored since, with where it came from: the site's share image, kept on purpose.
            {"url": f"{at}/facebook.png", "alt": None, "kind": "og_image", "page": at},
        ],
    }
    found = scans.found_of(BrandScan(found=stored))
    assert [x["url"] for x in found["logos"]] == [f"{at}/logo.png", f"{at}/twitter.png"]
    assert [x["url"] for x in found["images"]] == [f"{at}/team.png", f"{at}/facebook.png"]
    assert len(stored["images"]) == 4  # what is stored is left alone


OLD_TEAM = rf"https://{HOST}/\/\/cdn.example.test/api/static/1/team.jpg"
TEAM = "https://cdn.example.test/api/static/1/team.jpg"


def test_an_earlier_scan_gives_its_pictures_at_the_address_a_browser_loads() -> None:
    stored: dict[str, Any] = {
        "tagline": {"text": "Fly for less", "page": "/"},
        "logos": [{"url": rf"https://{HOST}/\/\/cdn.example.test/brand.png", "kind": "img"}],
        "images": [
            {"url": OLD_TEAM, "alt": "Our team", "page": f"https://{HOST}/about"},
            {"url": f"https://{HOST}/img/beach.jpg", "alt": "A beach", "page": f"https://{HOST}/"},
            # The same picture, found on another page in its tidy form: shown once.
            {"url": TEAM, "alt": None, "page": f"https://{HOST}/why"},
        ],
    }
    found = scans.found_of(BrandScan(found=stored))
    assert found["logos"] == [{"url": "https://cdn.example.test/brand.png", "kind": "img"}]
    assert found["images"] == [
        {"url": TEAM, "alt": "Our team", "page": f"https://{HOST}/about"},
        {"url": f"https://{HOST}/img/beach.jpg", "alt": "A beach", "page": f"https://{HOST}/"},
    ]
    assert found["tagline"] == stored["tagline"]
    assert stored["images"][0]["url"] == OLD_TEAM  # what is stored is left alone
    # A refresh that reads the same pictures correctly reports no change in them.
    again = {**stored, "logos": found["logos"], "images": found["images"]}
    assert scans.compare(found, again) == {}
    assert scans.found_of(BrandScan(found={})) == {"logos": [], "images": []}


async def test_an_earlier_scan_shows_and_keeps_pictures_written_with_escaped_slashes(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    written = rb'<img src="\/\/cdn.example.test/api/static/1/team.jpg" alt="Our team">'
    web = site(home().replace(b"<h1>", written + b"<h1>"))

    async def as_before(data: bytes, url: str, mode: str) -> brand_facts.BrandFacts:
        """The reader as it was before 2026-12-22: the picture as a path of the site itself."""
        facts = await brand_facts.read(data, url, mode)
        facts.images[:] = [
            brand_facts.Image(OLD_TEAM, x.alt, x.kind) if x.url == TEAM else x for x in facts.images
        ]
        return facts

    read_id = await read_site(client, test_db, s3_store, b, web)
    org = UUID(b["org"])
    made = await scans.scan(
        test_db.app_maker, s3_store, web.fetcher(), org, read_id, read_facts=as_before
    )
    assert made is not None
    assert [x["url"] for x in made.found["images"]] == [
        f"https://{HOST}/share.jpg",
        OLD_TEAM,
        f"https://{HOST}/img/beach.jpg",
    ]
    # Shown at the address a browser loads, which is also the one that can be kept.
    shown = await latest(client, b)
    assert [x["url"] for x in shown["found"]["images"]] == [
        f"https://{HOST}/share.jpg",
        TEAM,
        f"https://{HOST}/img/beach.jpg",
    ]
    kept = await keep(client, b, made.id, {"images": [TEAM], "pictures_owned": True})
    assert kept.status_code == 200, kept.text
    assert (await keep(client, b, made.id, {"images": [OLD_TEAM]})).status_code == 422
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        row = await session.get(BrandScan, made.id)
        assert row is not None
        assert [m["url"] for m in row.applied["media"]] == [TEAM]
        assert row.found == made.found  # a scan keeps what it found
    # A refresh reads the picture correctly and does not call it a new photo.
    again = await scan_of(client, test_db, s3_store, b, web)
    assert [x["url"] for x in again.found["images"]] == [x["url"] for x in shown["found"]["images"]]
    assert again.previous_scan_id == made.id
    assert "images" not in (again.changes or {})


async def media_of(test_db: DbHandles, b: dict[str, str], scan_id: UUID) -> dict[str, Any]:
    """The scan's lines for the pictures asked for, by address."""
    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(BrandScan, scan_id)
        assert row is not None
        return {m["url"]: dict(m) for m in row.applied["media"]}


async def test_a_picture_a_person_ticks_is_copied_whatever_robots_txt_says(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    """ADR-040. Many sites keep robots out of the folder their pictures are served from."""
    b = await brand(client)
    org = UUID(b["org"])
    ctx = OrgContext(org, "system", None)
    beach = f"https://{HOST}/img/beach.jpg"
    written = b'<img src="https://cdn.example.test/api/static/1/team.jpg" alt="Our team">'
    web = site(home().replace(b"<h1>", written + b"<h1>"))
    web.site("cdn.example.test", robots="User-agent: *\nDisallow: /api/\nDisallow: /static/\n")
    web.text("cdn.example.test", "/api/static/1/team.jpg", png((9, 9, 9)), "image/png")
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    made = await scan_of(client, test_db, s3_store, b, web)
    # The scan itself, which nobody asked a picture of, never went past robots.txt.
    assert "cdn.example.test/api/static/1/team.jpg" not in web.paths()

    kept = await keep(client, b, made.id, {"images": [TEAM, beach]})
    assert kept.json()["pictures"] == 2
    done = await site_media.fetch(test_db.app_maker, s3_store, web.fetcher(), org, made.id)
    assert (len(done.version_ids), done.refused) == (2, 0)
    media = await media_of(test_db, b, made.id)
    assert {m["status"] for m in media.values()} == {"copied"}
    async with tenant_session(ctx, test_db.app_maker) as session:
        created = {
            e.data["from_url"]: e.data.get("robots_txt")
            for e in await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "creative_asset.created")
                .order_by(AuditEvent.seq)
            )
        }
        # The record says for which picture robots.txt was set aside.
        assert created == {TEAM: "set_aside_for_person", beach: None}
        # Nobody said the pictures are the business's own, so none has a licence: quality
        # checks keep them out of posts until one is recorded.
        assert list(await session.scalars(select(AssetLicense.id))) == []
    # Once copied it is settled: ticking it once more asks for nothing.
    assert (await keep(client, b, made.id, {"images": [TEAM]})).json()["pictures"] == 0


async def test_a_picture_refused_for_robots_txt_earlier_can_be_ticked_again(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    org = UUID(b["org"])
    beach, share = f"https://{HOST}/img/beach.jpg", f"https://{HOST}/share.jpg"
    web = site(home())
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    made = await scan_of(client, test_db, s3_store, b, web)
    assert (await keep(client, b, made.id, {"images": [beach, share]})).status_code == 200
    # As the lines were written before ADR-040.
    async with tenant_session(OrgContext(org, "system", None), test_db.app_maker) as session:
        row = await session.get(BrandScan, made.id)
        assert row is not None
        reasons = {beach: "robots_txt", share: "too_large"}
        row.applied = {
            **row.applied,
            "media": [
                {**m, "status": "refused", "reason": reasons[m["url"]]}
                for m in row.applied["media"]
            ],
        }
    again = await keep(client, b, made.id, {"images": [beach, share], "pictures_owned": True})
    assert again.json()["pictures"] == 1  # only the one that can work this time
    media = await media_of(test_db, b, made.id)
    assert len(media) == 2
    assert media[beach] == {
        "url": beach,
        "kind": "image",
        "alt": "A beach",
        "owned": True,
        "status": "requested",
    }
    assert (media[share]["status"], media[share]["reason"]) == ("refused", "too_large")


async def test_a_picture_whose_site_is_down_does_not_hold_up_the_others(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    org = UUID(b["org"])
    beach, share = f"https://{HOST}/img/beach.jpg", f"https://{HOST}/share.jpg"
    web = site(home())
    web.text(HOST, "/img/beach.jpg", png((0, 82, 155)), "image/png")
    web.answer(HOST, "/share.jpg", lambda _r: httpx.Response(503))
    made = await scan_of(client, test_db, s3_store, b, web)
    assert (await keep(client, b, made.id, {"images": [share, beach]})).status_code == 200

    # The first picture's site is down: the second is copied, and the run is tried again.
    with pytest.raises(FetchUnavailableError):
        await site_media.fetch(test_db.app_maker, s3_store, web.fetcher(), org, made.id)
    media = await media_of(test_db, b, made.id)
    assert (media[share]["status"], media[beach]["status"]) == ("requested", "copied")

    # The last try gives up on it with a reason, and still hands over the copy an earlier
    # try made, so that it is checked and not left waiting for ever.
    done = await site_media.fetch(
        test_db.app_maker, s3_store, web.fetcher(), org, made.id, last_try=True
    )
    media = await media_of(test_db, b, made.id)
    assert (media[share]["status"], media[share]["reason"]) == ("refused", "unavailable")
    assert [str(v) for v in done.version_ids] == [media[beach]["version_id"]]
    assert done.refused == 1

    # The site is back: ticking the picture again copies it.
    web.text(HOST, "/share.jpg", png((7, 7, 7)), "image/png")
    assert (await keep(client, b, made.id, {"images": [share]})).json()["pictures"] == 1
    await site_media.fetch(test_db.app_maker, s3_store, web.fetcher(), org, made.id)
    assert (await media_of(test_db, b, made.id))[share]["status"] == "copied"


def test_only_real_pictures_are_kept() -> None:
    assert scan_pictures.looks_like("image/png", png((1, 2, 3)))
    assert scan_pictures.looks_like("image/jpeg", b"\xff\xd8\xff\xe0rest")
    assert scan_pictures.looks_like("image/webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ")
    assert not scan_pictures.looks_like("image/png", b"<html>")
    assert not scan_pictures.looks_like("image/svg+xml", b"<svg/>")


# --- in the worker ------------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.mark.temporal
async def test_a_finished_read_is_scanned_in_the_worker(
    client: AsyncClient,
    temporal_client: Client,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")
    b = await brand(client)
    await drain(relay_maker)
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)), "image/png")
    read_id = await read_site(client, test_db, s3_store, b, web)
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    fetching = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        fetcher=web.fetcher(),
        scanner=ScriptedScanner(),
    )
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", fetching)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                BrandScanWorkflow.run, f"brand-scan:{read_id}"
            )
            report: BrandScanReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.aclose()
    assert report.status == "scanned"
    shown = await latest(client, b)
    assert shown["id"] == str(report.scan_id)
    # The style sheet was fetched by the connectors worker, and the logo copied.
    assert shown["found"]["stylesheets_read"] == 1
    assert list(shown["picture_links"]) == [f"https://{HOST}/logo.png"]


@pytest.mark.temporal
async def test_kept_pictures_are_copied_in_the_workers(
    client: AsyncClient,
    temporal_client: Client,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")
    b = await brand(client)
    web = site(home())
    web.text(HOST, "/logo.png", png((228, 0, 43)), "image/png")
    made = await scan_of(client, test_db, s3_store, b, web)
    await drain(relay_maker)
    kept = await keep(client, b, made.id, {"logos": [f"https://{HOST}/logo.png"]})
    assert kept.json()["pictures"] == 1
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        fetcher=web.fetcher(),
        media=build_media_gateway(settings, ledger=test_db.app_maker),
        scanner=ScriptedScanner(),
    )
    try:
        async with (
            build_worker(temporal_client, settings, "orchestration", deps),
            build_worker(temporal_client, settings, "connectors", deps),
            build_worker(temporal_client, settings, "agents", deps),
        ):
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            ctx = OrgContext(UUID(b["org"]), "system", None)
            async with tenant_session(ctx, test_db.app_maker) as session:
                event = await session.scalar(
                    select(OutboxEvent).where(OutboxEvent.event_type == scans.MEDIA_REQUESTED)
                )
            assert event is not None
            handle = temporal_client.get_workflow_handle_for(
                BrandScanMediaWorkflow.run, f"brand-scan-media:{made.id}:{event.id}"
            )
            report: BrandScanMediaReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.aclose()
    assert (report.copied, report.refused) == (1, 0)
    async with tenant_session(ctx, test_db.app_maker) as session:
        (version,) = list(
            await session.scalars(
                select(AssetVersion).where(AssetVersion.brand_id == UUID(b["brand"]))
            )
        )
    assert version.status == "stored"
