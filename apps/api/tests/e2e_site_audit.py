"""Reads a brand's site and audits it, as the SiteRead and SiteAudit workflows would, for
the browser tests (apps/web/e2e). No Temporal worker and no network: a stand-in web answers
for the site's domain instead. Test data only; not part of the product.

    uv run python -m tests.e2e_site_audit <org id> <brand id> <domain> [fixed]

The stand-in site lists ``/``, ``/about`` and ``/gone`` in its sitemap. The home page links
to both; ``/about`` has no meta description and ``/gone`` answers 404. With ``fixed``,
``/about`` has its description and ``/gone`` is back.
"""

import asyncio
import sys
from uuid import UUID

import httpx
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.iam.models import Membership
from mos.research import capture
from mos.research import site as sites
from mos.research.fetch import FetchRefusedError, PageFetcher
from mos.website import audit


def page(title: str, url: str, description: str | None, links: tuple[str, ...] = ()) -> bytes:
    meta = f'<meta name="description" content="{description}">' if description else ""
    anchors = "".join(f'<a href="{href}">more</a>' for href in links)
    return (
        f'<html><head><title>{title}</title>{meta}<link rel="canonical" href="{url}"></head>'
        f"<body><p>{title}.</p>{anchors}</body></html>"
    ).encode()


def pages(domain: str, fixed: bool) -> dict[str, tuple[str, bytes]]:
    base = f"https://{domain}"
    html = "text/html; charset=utf-8"
    listed = "".join(f"<url><loc>{base}{p}</loc></url>" for p in ("/", "/about", "/gone"))
    found = {
        "/robots.txt": ("text/plain", f"User-agent: *\nSitemap: {base}/sitemap.xml\n".encode()),
        "/sitemap.xml": (
            "application/xml",
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{listed}</urlset>'.encode(),
        ),
        "/": (html, page("Home", f"{base}/", "Flights and hotels", ("/about", "/gone"))),
        "/about": (html, page("About us", f"{base}/about", "Who we are" if fixed else None)),
    }
    if fixed:
        found["/gone"] = (html, page("Back again", f"{base}/gone", "Back"))
    return found


async def run(org_id: UUID, brand_id: UUID, domain: str, fixed: bool) -> str:
    served = pages(domain, fixed)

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
        read_id = (await sites.request(session, person, brand_id, domain)).id
    fetcher = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    store = S3ObjectStore.from_settings(get_settings())
    for capture_id in await sites.discover(maker, fetcher, org_id, read_id, store):
        await capture.capture(maker, store, fetcher, org_id, capture_id)
    await sites.finish(maker, org_id, read_id)
    made = await audit.audit_read(maker, store, org_id, read_id)
    if made is None:
        raise SystemExit(f"no active site at {domain}")
    return f"{made.id} found {made.found} opened {made.opened} fixed {made.fixed}"


if __name__ == "__main__":
    org, brand, domain = UUID(sys.argv[1]), UUID(sys.argv[2]), sys.argv[3]
    sys.stdout.write(asyncio.run(run(org, brand, domain, sys.argv[4:] == ["fixed"])) + "\n")
