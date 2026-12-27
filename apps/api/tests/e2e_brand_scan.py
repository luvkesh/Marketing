"""Reads a brand's website and scans it, as the SiteRead and BrandScan workflows would, for
the browser tests (apps/web/e2e). No Temporal worker and no network: a stand-in web answers
for the site's domain instead. Test data only; not part of the product.

    uv run python -m tests.e2e_brand_scan <org id> <brand id> <domain> [changed]

The stand-in home page names the business (a travel agency in India serving the Emirates, in
English with a Hindi version, on Instagram and WhatsApp), its tagline, a red theme colour, the
Poppins font, a logo and a wide photo (both served, so the scan keeps its own copies) and one
product (Goa trip, INR 24,999). With ``changed``, the tagline and theme colour are new and the
product costs INR 21,999.
"""

import asyncio
import io
import json
import sys
from uuid import UUID

import httpx
from PIL import Image
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.malware import DisabledScanner
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.research import brand_scan, capture, scan_pictures
from mos.research import site as sites
from mos.research.fetch import FetchRefusedError, PageFetcher
from mos.research.models import OPEN_SITE_READ, ResearchSiteRead

# A 1x1 red PNG: the logo the stand-in site serves.
LOGO = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c4944415408d763f8cfc000000301010018dd8db00000000049454e44ae426082"
)


def beach() -> bytes:
    """A photo much wider than it is tall, plain but for its right end."""
    photo = Image.new("RGB", (640, 160), "#ffffff")
    photo.paste("#0a84ff", (560, 0, 640, 160))
    out = io.BytesIO()
    photo.save(out, "PNG")
    return out.getvalue()


def home(domain: str, changed: bool) -> bytes:
    base = f"https://{domain}"
    color = "#0a7d3b" if changed else "#e4002b"
    tagline = "Fly smarter" if changed else "Fly for less"
    item = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Goa trip",
        "url": f"{base}/goa",
        "offers": {"price": "21999" if changed else "24999", "priceCurrency": "INR"},
    }
    business = {
        "@context": "https://schema.org",
        "@type": "TravelAgency",
        "name": "Scan Travels",
        "address": {"@type": "PostalAddress", "addressCountry": "IN"},
        "areaServed": ["AE"],
        "sameAs": ["https://www.instagram.com/scantravels/"],
    }
    return f"""<html lang="en-IN"><head><title>Scan Travels</title>
<link rel="alternate" hreflang="hi-IN" href="{base}/hi">
<script type="application/ld+json">{json.dumps(business)}</script>
<meta property="og:site_name" content="Scan Travels">
<meta name="description" content="Flights and holidays.">
<meta name="theme-color" content="{color}">
<style>h1 {{ font-family: 'Poppins', sans-serif; color: {color}; }}</style>
<script type="application/ld+json">{json.dumps(item)}</script>
</head><body><h1>{tagline}</h1><img class="logo" src="/logo.png" alt="Scan Travels">
<img src="/beach.png" alt="The beach at Goa">
<p>Holidays.</p><a href="https://wa.me/919800000000">Chat with us</a></body></html>""".encode()


async def run(org_id: UUID, brand_id: UUID, domain: str, changed: bool) -> str:
    base = f"https://{domain}"
    html = "text/html; charset=utf-8"
    served = {
        "/robots.txt": ("text/plain", f"User-agent: *\nSitemap: {base}/sitemap.xml\n".encode()),
        "/sitemap.xml": (
            "application/xml",
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{base}/</loc>'
            "</url></urlset>".encode(),
        ),
        "/": (html, home(domain, changed)),
        "/logo.png": ("image/png", LOGO),
        "/beach.png": ("image/png", beach()),
    }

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
        # Setup's first step may have asked for the read already: finish that one.
        open_read = await session.scalar(
            select(ResearchSiteRead.id).where(
                ResearchSiteRead.brand_id == brand_id,
                ResearchSiteRead.domain == domain,
                ResearchSiteRead.status.in_(OPEN_SITE_READ),
            )
        )
        read_id = open_read or (await sites.request(session, person, brand_id, domain)).id
    fetcher = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    store = S3ObjectStore.from_settings(get_settings())
    for capture_id in await sites.discover(maker, fetcher, org_id, read_id, store):
        await capture.capture(maker, store, fetcher, org_id, capture_id)
    await sites.finish(maker, org_id, read_id)
    made = await brand_scan.scan(maker, store, fetcher, org_id, read_id)
    if made is None:
        raise SystemExit("the read did not finish")
    await scan_pictures.copy(maker, store, fetcher, org_id, made.id, scanner=DisabledScanner())
    return f"{made.id} {made.status} changed {sorted(made.changes or {})}"


if __name__ == "__main__":
    org, brand, domain = UUID(sys.argv[1]), UUID(sys.argv[2]), sys.argv[3]
    sys.stdout.write(asyncio.run(run(org, brand, domain, sys.argv[4:] == ["changed"])) + "\n")
