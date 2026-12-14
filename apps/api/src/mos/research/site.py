"""Reading the brand's own website into research (backlog 3.2.1; PRD BI-03).

An owner confirms the brand's domain (``request``); the outbox relay starts ``SiteRead``,
whose worker activity calls ``discover``: it reads the site's robots.txt and its sitemaps
(the ones robots.txt names on the site, else ``/sitemap.xml``; one level of sitemap index,
at most five files), and picks at most ``max_pages`` pages of the site that robots.txt
allows, the home page first and then the shallowest paths. Each page becomes a
``ResearchCapture`` naming the read, which the workflow captures one at a time with the
same fetcher and rules as any capture (``mos.research.capture``); ``finish`` closes the
read once every page has an outcome. Without a readable sitemap only the home page is read.
The pages the sitemaps listed are kept in object storage, and a finished read emits
``research.site_read_finished``, from which the brand's site is audited (backlog 6.3.3).

Sitemaps are read with a pattern for ``<loc>`` elements, never an XML parser, so a hostile
file cannot expand entities or reach other files. Reading public pages changes nothing
outside, so this is not an Action Gateway action; the pages become sources a draft agent may
later read, and nothing in the brand profile changes without a person accepting it.

Source: sitemaps.org protocol (read 2026-12-14): https://www.sitemaps.org/protocol.html
(``<urlset>``/``<sitemapindex>``, ``<loc>``, entity escaping, 50,000 URLs per file).
"""

import contextlib
import hashlib
import html
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from protego import Protego
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectExistsError, ObjectStore
from mos.outbox import service as outbox
from mos.research.capture import MAX_URL
from mos.research.fetch import (
    AGENT,
    XML_TYPES,
    FetchRefusedError,
    PageFetcher,
    target,
)
from mos.research.models import OPEN_SITE_READ, ResearchCapture, ResearchSiteRead

MAX_PAGES = 50
MAX_SITEMAP_FILES = 5
# The protocol's limit per sitemap file; more is not read.
MAX_LISTED = 50_000
_LOC = re.compile(r"<loc>\s*([^<\s][^<]{0,1999})</loc>", re.IGNORECASE)
_INDEX = re.compile(r"<sitemapindex[\s>]", re.IGNORECASE)
# Files rather than pages: not worth one of the 50 pages.
_FILES = frozenset(
    {
        "pdf", "jpg", "jpeg", "png", "gif", "webp", "svg", "ico", "zip", "gz", "xml", "json",
        "css", "js", "mp3", "mp4", "mov", "webm", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    }
)  # fmt: skip
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def normalize_domain(value: str) -> str:
    """The site's host name from a domain or a URL ("https://www.Example.com/about" →
    "example.com"): lower case, IDNA, without "www.". No addresses, ports or user names."""
    text = value.strip()
    if "://" not in text:
        text = f"https://{text}"
    try:
        url = httpx.URL(text)
        host = url.raw_host.decode("ascii").lower().rstrip(".")
    except (httpx.InvalidURL, UnicodeError, ValueError):
        raise _invalid("that is not a domain") from None
    if url.userinfo or url.port is not None:
        raise _invalid("give the domain alone, without a user name or port")
    host = host.removeprefix("www.")
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or not all(_LABEL.match(part) for part in labels):
        raise _invalid("that is not a domain")
    if labels[-1].isdigit():
        raise _invalid("give the site's domain, not an address")
    return host


def _invalid(detail: str) -> ProblemError:
    return ProblemError(422, "invalid_domain", detail)


def same_site(host: str, domain: str) -> bool:
    return host in (domain, f"www.{domain}")


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    domain: str,
    *,
    max_pages: int = MAX_PAGES,
) -> ResearchSiteRead:
    """Queues a read of the brand's site. The caller has checked the owner's permission
    and their confirmation of the domain."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "an owner must confirm the domain")
    if not 1 <= max_pages <= MAX_PAGES:
        raise ProblemError(422, "validation_failed", f"read 1 to {MAX_PAGES} pages")
    host = normalize_domain(domain)
    row = ResearchSiteRead(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        domain=host,
        max_pages=max_pages,
        status="requested",
        sitemaps=[],
        requested_by=ctx.user_id,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        running = await session.scalar(
            select(ResearchSiteRead.id).where(
                ResearchSiteRead.brand_id == brand_id,
                ResearchSiteRead.status.in_(OPEN_SITE_READ),
            )
        )
        raise ProblemError(
            409,
            "site_read_in_progress",
            "the brand's site is being read; wait for it to finish",
            {"site_read_id": str(running)} if running else None,
        ) from None
    await audit.record(
        session,
        ctx,
        "research.site_read_requested",
        "research_site_read",
        row.id,
        {"brand_id": str(brand_id), "domain": host, "max_pages": max_pages, "confirmed": True},
    )
    await outbox.emit(
        session,
        ctx,
        "research.site_read_requested",
        "research_site_read",
        row.id,
        {"brand_id": str(brand_id)},
    )
    return row


def sitemap_locations(body: bytes) -> tuple[bool, list[str]]:
    """Whether the file is a sitemap index, and the URLs its ``<loc>`` elements hold."""
    text = body.decode("utf-8", errors="replace")
    found = [html.unescape(m.group(1)).strip() for m in _LOC.finditer(text)]
    return bool(_INDEX.search(text)), found[:MAX_LISTED]


def is_file(path: str) -> bool:
    """Whether the path names a file (a PDF, an image...) rather than a page."""
    name = path.rsplit("/", 1)[-1]
    return "." in name and name.rpartition(".")[2].lower() in _FILES


def _depth(path: str) -> int:
    return len([part for part in path.split("/") if part])


def choose(domain: str, listed: Sequence[str], rules: Protego | None, limit: int) -> list[str]:
    """The pages to read: the home page first, then the shallowest listed pages of the site
    in the sitemaps' order, robots.txt allowing; no files, no repeats."""
    candidates = [f"https://{domain}/", *listed]
    picked: dict[str, tuple[int, int, int]] = {}
    for order, url in enumerate(candidates):
        try:
            at = target(url)
        except FetchRefusedError:
            continue
        canonical = at.url
        path = urlsplit(canonical).path
        if (
            not same_site(at.host, domain)
            or len(canonical) > MAX_URL
            or canonical in picked
            or is_file(path)
            or (rules is not None and not rules.can_fetch(canonical, AGENT))
        ):
            continue
        picked[canonical] = (0 if order == 0 else 1, _depth(path), order)
    return sorted(picked, key=lambda u: picked[u])[:limit]


async def _sitemaps(
    fetcher: PageFetcher, domain: str, rules: Protego | None
) -> tuple[list[str], list[str]]:
    """The sitemaps read and the page URLs they list. A sitemap that is refused (missing,
    not XML, robots.txt) is skipped; one that cannot be reached is retried by the caller."""
    named = [u for u in (rules.sitemaps if rules else ()) if _on_site(u, domain)]
    queue = list(dict.fromkeys(named)) or [f"https://{domain}/sitemap.xml"]
    read: list[str] = []
    pages: list[str] = []
    seen: set[str] = set()
    while queue and len(read) < MAX_SITEMAP_FILES:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            page = await fetcher.fetch(url, types=XML_TYPES)
        except FetchRefusedError:
            continue
        read.append(page.url)
        index, found = sitemap_locations(page.body)
        if index:
            queue.extend(u for u in found if _on_site(u, domain))
        else:
            pages.extend(found)
    return read, pages[:MAX_LISTED]


def _on_site(url: str, domain: str) -> bool:
    try:
        return same_site(target(url).host, domain)
    except FetchRefusedError:
        return False


async def _capture_ids(session: AsyncSession, site_read_id: UUID) -> list[UUID]:
    rows = await session.scalars(
        select(ResearchCapture.id)
        .where(ResearchCapture.site_read_id == site_read_id)
        .order_by(ResearchCapture.created_at, ResearchCapture.id)
    )
    return list(rows)


def listed_pages(domain: str, listed: Sequence[str]) -> list[str]:
    """The site's pages among the URLs the sitemaps listed, as the fetcher writes them,
    each once, in the sitemaps' order."""
    found: dict[str, None] = {}
    for url in listed:
        try:
            at = target(url)
        except FetchRefusedError:
            continue
        if same_site(at.host, domain) and len(at.url) <= MAX_URL:
            found.setdefault(at.url)
    return list(found)


def listed_key(org_id: UUID, brand_id: UUID, site_read_id: UUID, digest: str) -> str:
    return f"org/{org_id}/brand/{brand_id}/research/site-reads/{site_read_id}/{digest}/listed.txt"


async def discover(
    maker: async_sessionmaker[AsyncSession],
    fetcher: PageFetcher,
    org_id: UUID,
    site_read_id: UUID,
    store: ObjectStore | None = None,
) -> list[UUID]:
    """Finds the pages to read and queues each as a capture of this read; returns their
    capture ids in reading order. Run again for a read past this step, it returns the same
    ids. ``FetchUnavailableError`` propagates, for a retry; a site that must not or cannot
    be read (unknown host, a private address) fails the read with the reason. With a
    ``store``, the site's pages the sitemaps listed are kept there for audits (6.3.3)."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id)
        if row is None:
            raise not_found("site read")
        if row.status != "requested":
            return await _capture_ids(session, site_read_id)
        domain, limit, brand_id = row.domain, row.max_pages, row.brand_id
    try:
        rules = await fetcher.robots(f"https://{domain}/")
        read, listed = await _sitemaps(fetcher, domain, rules)
    except FetchRefusedError as err:
        await fail(maker, org_id, site_read_id, err.code, err.detail)
        return []
    pages = choose(domain, listed, rules, limit)
    kept: str | None = None
    if store is not None and read:
        body = "\n".join(listed_pages(domain, listed)).encode("utf-8")
        kept = listed_key(org_id, brand_id, site_read_id, hashlib.sha256(body).hexdigest())
        # A retry after the database step failed finds the same list stored already.
        with contextlib.suppress(ObjectExistsError):
            await store.put_once(kept, body, "text/plain; charset=utf-8")
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id, with_for_update=True)
        if row is None:
            raise not_found("site read")
        if row.status != "requested":
            return await _capture_ids(session, site_read_id)
        queued: list[str] = []
        # Distinct times keep the reading order (ids are random within a millisecond).
        start = datetime.now(UTC)
        for order, url in enumerate(pages):
            try:
                async with session.begin_nested():
                    session.add(
                        ResearchCapture(
                            organization_id=org_id,
                            brand_id=row.brand_id,
                            url=url,
                            status="requested",
                            requested_by=row.requested_by,
                            site_read_id=site_read_id,
                            created_at=start + timedelta(microseconds=order),
                        )
                    )
                    await session.flush()
                queued.append(url)
            except IntegrityError:  # a person asked for this page already; it is read there
                continue
        row.status = "reading"
        row.sitemaps = read
        row.listed_storage_key = kept
        row.pages_listed = len({u for u in listed if _on_site(u, domain)})
        await audit.record(
            session,
            ctx,
            "research.site_read_started",
            "research_site_read",
            site_read_id,
            {
                "brand_id": str(row.brand_id),
                "domain": domain,
                "sitemaps": read,
                "pages_listed": row.pages_listed,
                "pages": queued,
            },
        )
        ids = await _capture_ids(session, site_read_id)
    if not ids:
        await finish(maker, org_id, site_read_id)
    return ids


async def finish(
    maker: async_sessionmaker[AsyncSession], org_id: UUID, site_read_id: UUID
) -> ResearchSiteRead:
    """Closes a read whose pages all have an outcome."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id, with_for_update=True)
        if row is None:
            raise not_found("site read")
        if row.status != "reading":
            return row
        counts = await page_counts(session, [site_read_id])
        waiting = counts.get(site_read_id, {}).get("requested", 0)
        if waiting:
            raise ProblemError(409, "pages_waiting", f"{waiting} pages are still being read")
        row.status = "read"
        row.finished_at = datetime.now(UTC)
        await audit.record(
            session,
            ctx,
            "research.site_read_finished",
            "research_site_read",
            site_read_id,
            {"brand_id": str(row.brand_id), "pages": counts.get(site_read_id, {})},
        )
        # The brand's sites at this domain are audited from it (backlog 6.3.3).
        await outbox.emit(
            session,
            ctx,
            "research.site_read_finished",
            "research_site_read",
            site_read_id,
            {"domain": row.domain},
            brand_id=row.brand_id,
        )
        return row


async def fail(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    site_read_id: UUID,
    reason: str,
    detail: str | None = None,
) -> ResearchSiteRead:
    """Records that the site could not be read (refused, or unreachable after retries)."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id, with_for_update=True)
        if row is None:
            raise not_found("site read")
        if row.status != "requested":
            return row
        row.status = "failed"
        row.reason = reason[:40]
        row.detail = detail[:500] if detail else None
        row.finished_at = datetime.now(UTC)
        await audit.record(
            session,
            ctx,
            "research.site_read_failed",
            "research_site_read",
            site_read_id,
            {"brand_id": str(row.brand_id), "domain": row.domain, "reason": row.reason},
        )
        return row


async def page_counts(
    session: AsyncSession, site_read_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """For each read, how many of its pages are requested, captured, refused or failed."""
    rows = await session.execute(
        select(ResearchCapture.site_read_id, ResearchCapture.status, func.count())
        .where(ResearchCapture.site_read_id.in_(site_read_ids))
        .group_by(ResearchCapture.site_read_id, ResearchCapture.status)
    )
    counts: dict[UUID, dict[str, int]] = {}
    for read_id, status, n in rows:
        if read_id is not None:
            counts.setdefault(read_id, {})[status] = int(n)
    return counts


async def get(session: AsyncSession, brand_id: UUID, site_read_id: UUID) -> ResearchSiteRead:
    row = await session.get(ResearchSiteRead, site_read_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("site read")
    return row


async def reads(session: AsyncSession, brand_id: UUID, limit: int) -> list[ResearchSiteRead]:
    rows = await session.scalars(
        select(ResearchSiteRead)
        .where(ResearchSiteRead.brand_id == brand_id)
        .order_by(ResearchSiteRead.created_at.desc(), ResearchSiteRead.id.desc())
        .limit(limit)
    )
    return list(rows)


async def pages(session: AsyncSession, site_read_id: UUID) -> list[ResearchCapture]:
    rows = await session.scalars(
        select(ResearchCapture)
        .where(ResearchCapture.site_read_id == site_read_id)
        .order_by(ResearchCapture.created_at, ResearchCapture.id)
    )
    return list(rows)
