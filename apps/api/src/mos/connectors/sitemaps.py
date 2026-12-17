"""Sitemaps as CMSs serve them (backlog 6.9.4), read with the sitemaps.org protocol.

A CMS keeps its sitemap itself (WordPress core, Shopify and Webflow list new pages on their
own); the product never writes one. After a new page is verified, the connector worker
reads the sitemap back, and the page counts as published only when the sitemap lists its
address with a ``<lastmod>`` no earlier than the day it went out (``confirm_listed``).

Protocol (https://www.sitemaps.org/protocol.html): a ``<urlset>`` of ``<url>`` entries in the
namespace ``http://www.sitemaps.org/schemas/sitemap/0.9``, each with a ``<loc>`` and an
optional ``<lastmod>`` in W3C Datetime (a date, or a date and time with a time zone); a
``<sitemapindex>`` lists further sitemaps. A sitemap holds at most 50,000 URLs and 50 MB
uncompressed. The XML is the site's, so it is parsed with defusedxml (no entities, no DTDs).
"""

from datetime import UTC, date, datetime, timedelta
from typing import Final

from defusedxml import ElementTree

from mos.connectors.sdk import (
    Account,
    ConnectorError,
    SiteConnector,
    SitemapEntry,
    Verification,
)

NS: Final = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MAX_URLS: Final = 50_000
MAX_BYTES: Final = 50 * 1024 * 1024
LASTMOD_SLACK: Final = timedelta(days=1)


class SitemapError(ValueError):
    pass


def _lastmod(value: str | None) -> datetime | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), datetime.min.time(), UTC)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    # W3C Datetime with a time always carries a zone; one without is not a lastmod.
    return parsed if parsed.tzinfo is not None else None


def parse(raw: bytes) -> tuple[str, tuple[str, ...] | tuple[SitemapEntry, ...]]:
    """``("urlset", entries)`` or ``("sitemapindex", sitemap addresses)``."""
    if len(raw) > MAX_BYTES:
        raise SitemapError("the sitemap is larger than 50 MB")
    try:
        root = ElementTree.fromstring(raw)
    except Exception as exc:  # defusedxml raises several kinds, all of them a bad sitemap
        raise SitemapError(
            f"the sitemap is not XML a reader accepts ({type(exc).__name__})"
        ) from None
    if root.tag == f"{NS}sitemapindex":
        locs = tuple((s.findtext(f"{NS}loc") or "").strip() for s in root.findall(f"{NS}sitemap"))
        return "sitemapindex", tuple(loc for loc in locs if loc)
    if root.tag != f"{NS}urlset":
        raise SitemapError("the sitemap is neither a urlset nor a sitemap index")
    urls = root.findall(f"{NS}url")
    if len(urls) > MAX_URLS:
        raise SitemapError(f"the sitemap lists more than {MAX_URLS} addresses")
    entries = []
    for url in urls:
        loc = (url.findtext(f"{NS}loc") or "").strip()
        if loc:
            entries.append(SitemapEntry(loc, _lastmod(url.findtext(f"{NS}lastmod"))))
    return "urlset", tuple(entries)


def entries_of(raw: bytes) -> tuple[SitemapEntry, ...]:
    """The pages of one ``<urlset>`` (a connector follows an index itself)."""
    kind, found = parse(raw)
    if kind != "urlset":
        raise SitemapError("a sitemap index lists sitemaps, not pages")
    return tuple(e for e in found if isinstance(e, SitemapEntry))


def _same(a: str, b: str) -> bool:
    return a.rstrip("/") == b.rstrip("/")


async def confirm_listed(
    connector: SiteConnector, account: Account, verified: Verification, since: datetime
) -> Verification:
    """``verified`` if the sitemap read back lists its page with a ``lastmod`` no more than
    a day before ``since`` (a date-only ``lastmod`` may be in the site's time zone, and a
    retry after a lost answer may come the next day); otherwise not verified, with what
    the sitemap showed."""
    if verified.url is None:
        return Verification(False, "the CMS gave no address to look for in the sitemap")
    try:
        sitemap = await connector.read_sitemap(account)
    except (ConnectorError, SitemapError) as exc:
        return Verification(False, f"its sitemap could not be read back ({str(exc)[:200]})")
    entry = next((e for e in sitemap.entries if _same(e.loc, verified.url)), None)
    if entry is None:
        return Verification(False, f"its sitemap {sitemap.url} does not list the page yet")
    if entry.lastmod is None:
        return Verification(False, f"its sitemap {sitemap.url} lists the page without a lastmod")
    if entry.lastmod.astimezone(UTC).date() < since.astimezone(UTC).date() - LASTMOD_SLACK:
        return Verification(
            False,
            f"its sitemap {sitemap.url} lists the page with an older lastmod "
            f"({entry.lastmod.isoformat()})",
        )
    return Verification(
        True,
        f"{verified.detail}; its sitemap {sitemap.url} lists it with lastmod "
        f"{entry.lastmod.isoformat()}",
        verified.url,
    )
