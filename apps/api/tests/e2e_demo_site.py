"""Reads and scans the website of the videos' demo business, "Sunrise Holidays", as the SiteRead
and BrandScan workflows would. Recording only (tools/video, the onboarding video): no Temporal
worker and no network, a stand-in web answers for the made-up domain. Test data only; not part
of the product.

    uv run python -m tests.e2e_demo_site <org id> <brand id> <domain> read|scan|all

`read` finishes the read the setup's first step asked for; `scan` then picks out the facts (and,
where the app keeps its own copies of a scan's pictures, copies them). The video shows the
app's reading screen between the two.

The stand-in site: a travel agency in India that also serves the Emirates, in English with a
Hindi version, on Instagram and WhatsApp; a green theme colour, the Poppins font, a logo and
three trips with prices and photos. The pictures are drawn here, pixel by pixel, so nothing
comes from anywhere else.
"""

import asyncio
import json
import math
import struct
import sys
import zlib
from collections.abc import Callable
from uuid import UUID

import httpx
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.malware import DisabledScanner
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.research import brand_scan, capture
from mos.research import site as sites
from mos.research.fetch import FetchRefusedError, PageFetcher
from mos.research.models import ResearchSiteRead

NAME = "Sunrise Holidays"
GREEN = (10, 125, 59)
TRIPS = [
    (
        "Kerala backwaters, five days",
        "kerala",
        "24999",
        ((255, 196, 120), (46, 139, 87), (20, 90, 70)),
    ),
    ("Goa long weekend", "goa", "14999", ((255, 170, 110), (40, 150, 190), (236, 214, 160))),
    ("Dubai family week", "dubai", "64999", ((250, 160, 90), (120, 170, 220), (226, 190, 130))),
]


PixelFn = Callable[[int, int], tuple[int, int, int]]


def png(width: int, height: int, pixel: PixelFn) -> bytes:
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(pixel(x, y))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = min(max(t, 0.0), 1.0)
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def logo() -> bytes:
    """A green rounded tile with a rising sun over two waves."""
    size = 192

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        cx, cy, r = size / 2, size * 0.58, size * 0.24
        inset = min(x, y, size - 1 - x, size - 1 - y)
        corner = 36
        dx, dy = (
            max(corner - x, x - (size - 1 - corner), 0),
            max(corner - y, y - (size - 1 - corner), 0),
        )
        if inset < 0 or dx * dx + dy * dy > corner * corner:
            return (255, 255, 255)
        wave = size * 0.66 + 6 * math.sin(x / 11)
        if y > wave:
            return (255, 255, 255) if (y - wave) % 22 < 9 else GREEN
        if (x - cx) ** 2 + (y - cy) ** 2 < r * r:
            return (247, 190, 64)
        return GREEN

    return png(size, size, pixel)


def photo(
    sky: tuple[int, int, int], water: tuple[int, int, int], land: tuple[int, int, int]
) -> bytes:
    """A small landscape: a warm sky with a low sun, a strip of land, then water."""
    w, h = 480, 300

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        horizon = h * 0.55 + 10 * math.sin(x / 47)
        if (x - w * 0.7) ** 2 + (y - h * 0.42) ** 2 < 28**2:
            return (255, 236, 170)
        if y < horizon:
            return mix((255, 240, 220), sky, y / horizon)
        if y < horizon + 22:
            return land
        return mix(water, (20, 60, 90), (y - horizon) / h)

    return png(w, h, pixel)


def product(base: str, name: str, slug: str, price: str) -> dict[str, object]:
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": name,
        "url": f"{base}/{slug}",
        "image": f"{base}/{slug}.png",
        "offers": {"price": price, "priceCurrency": "INR"},
    }


def home(domain: str) -> bytes:
    base = f"https://{domain}"
    business = {
        "@context": "https://schema.org",
        "@type": "TravelAgency",
        "name": NAME,
        "logo": f"{base}/logo.png",
        "address": {"@type": "PostalAddress", "addressCountry": "IN"},
        "areaServed": ["AE"],
        "sameAs": ["https://www.instagram.com/sunriseholidays.demo/"],
    }
    items = "".join(
        f'<script type="application/ld+json">{json.dumps(product(base, n, s, p))}</script>'
        for n, s, p, _ in TRIPS
    )
    pictures = "".join(f'<img src="/{s}.png" alt="{n}">' for n, s, _, _ in TRIPS)
    color = "#{:02x}{:02x}{:02x}".format(*GREEN)
    return f"""<html lang="en-IN"><head><title>{NAME}</title>
<link rel="alternate" hreflang="hi-IN" href="{base}/hi">
<script type="application/ld+json">{json.dumps(business)}</script>
<meta property="og:site_name" content="{NAME}">
<meta property="og:image" content="{base}/kerala.png">
<meta name="description" content="Family holidays, honeymoon trips and weekend getaways.">
<meta name="theme-color" content="{color}">
<style>h1 {{ font-family: 'Poppins', sans-serif; color: {color}; }}</style>
{items}
</head><body><h1>Holidays that plan themselves</h1><img class="logo" src="/logo.png"
alt="{NAME} logo">
<p>Family holidays, honeymoon trips and weekend getaways.</p>{pictures}
<a href="https://wa.me/919800000000">Chat with us</a></body></html>""".encode()


async def run(org_id: UUID, brand_id: UUID, domain: str, stage: str) -> str:
    base = f"https://{domain}"
    served: dict[str, tuple[str, bytes]] = {
        "/robots.txt": ("text/plain", f"User-agent: *\nSitemap: {base}/sitemap.xml\n".encode()),
        "/sitemap.xml": (
            "application/xml",
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{base}/</loc>'
            "</url></urlset>".encode(),
        ),
        "/": ("text/html; charset=utf-8", home(domain)),
        "/logo.png": ("image/png", logo()),
    }
    for _, slug, _, colours in TRIPS:
        served[f"/{slug}.png"] = ("image/png", photo(*colours))

    def answer(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] != domain or request.url.path not in served:
            return httpx.Response(404)
        kind, body = served[request.url.path]
        return httpx.Response(200, content=body, headers={"content-type": kind})

    async def resolve(host: str, _port: int) -> list[str]:
        if host != domain:
            raise FetchRefusedError("unknown_host", host)
        return ["93.184.215.14"]

    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org_id, Membership.role == "owner")
            .limit(1)
        )
    if owner is None:
        raise SystemExit("the organization has no owner")
    person = OrgContext(org_id=org_id, actor_type="user", actor_id=owner, user_id=owner)
    async with tenant_session(person, maker) as session:
        # The setup's first step asked for this read: finish that one.
        read_id = await session.scalar(
            select(ResearchSiteRead.id)
            .where(ResearchSiteRead.brand_id == brand_id, ResearchSiteRead.domain == domain)
            .order_by(ResearchSiteRead.created_at.desc())
            .limit(1)
        )
        if read_id is None:
            read_id = (await sites.request(session, person, brand_id, domain)).id
    fetcher = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    store = S3ObjectStore.from_settings(get_settings())
    out = []
    if stage in ("read", "all"):
        for capture_id in await sites.discover(maker, fetcher, org_id, read_id, store):
            await capture.capture(maker, store, fetcher, org_id, capture_id)
        await sites.finish(maker, org_id, read_id)
        out.append("read")
    if stage in ("scan", "all"):
        made = await brand_scan.scan(maker, store, fetcher, org_id, read_id)
        if made is None:
            raise SystemExit("the read did not finish")
        try:  # the app's own copies of the scan's pictures, where this version has them
            from mos.research import scan_pictures  # type: ignore[attr-defined,unused-ignore]
        except ImportError:
            pass
        else:
            await scan_pictures.copy(
                maker, store, fetcher, org_id, made.id, scanner=DisabledScanner()
            )
        out.append(f"{made.status} changed {sorted(made.changes or {})}")
    return " ".join(out)


if __name__ == "__main__":
    org, brand, domain, stage = UUID(sys.argv[1]), UUID(sys.argv[2]), sys.argv[3], sys.argv[4]
    if stage not in ("read", "scan", "all"):
        raise SystemExit("stage is read, scan or all")
    sys.stdout.write(asyncio.run(run(org, brand, domain, stage)) + "\n")
