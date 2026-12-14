"""A technical audit of a site from a finished read of it (backlog 6.3.3).

When a read of the brand's website finishes (``research.site_read_finished``), the
SiteAudit workflow audits the brand's active site at that domain (``audit_read``). What is
checked is what the read stored: each page's outcome, and the HTML of the pages it captured
(parsed in a child process, ``mos.website.page_facts``). Nothing is fetched again.

- Status: a page that answered 4xx (``http_error``) or could not be read after retries
  (``unreachable``); an address the sitemap lists that redirects (``redirect``).
- Indexing: a robots meta tag saying ``noindex`` (or ``none``) on the home page or a page the
  sitemap lists (``noindex``).
- Titles and descriptions: missing, or the same on several pages meant to be indexed (no
  ``noindex``, no canonical pointing elsewhere).
- Canonicals: none, several, one on another site, one to a page that answered an error.
- Links: a link to a page of this read that answered an error (``broken_link``). Links to
  pages the read did not fetch are not checked; a read fetches at most 50 pages.
- Sitemap coverage: no sitemap read (``no_sitemap``), or a page of the site that read pages
  link to and the sitemaps do not list (``not_in_sitemap``; links with a query are left out).

Issues are kept per site. One found again stays open (with what was found this time); an
open one is fixed once an audit checked its page again and did not find it: the page's
status for status issues, the page's HTML for the others, the sitemaps for sitemap
issues. A read older than the site's latest audit changes nothing. Fixes are made as site
changes (6.1), never here.
"""

import hashlib
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.core.storage import ObjectStore
from mos.research.fetch import MAX_BYTES, FetchRefusedError, target
from mos.research.models import ResearchCapture, ResearchSiteRead, ResearchSource
from mos.research.site import is_file, same_site
from mos.website import page_facts
from mos.website.models import ISSUE_KINDS, SEVERITIES, Site, SiteAudit, SiteAuditIssue
from mos.website.page_facts import FactsError, PageFacts

# Kinds above this many issues in one audit keep the first ones (by page) and close none.
MAX_PER_KIND = 200
MAX_LISTED_BYTES = 8 * 1024 * 1024
MAX_DETAIL = 500
SEVERITY: dict[str, str] = {
    "http_error": "high",
    "unreachable": "high",
    "redirect": "low",
    "noindex": "high",
    "missing_title": "high",
    "duplicate_title": "medium",
    "missing_description": "medium",
    "duplicate_description": "low",
    "missing_canonical": "low",
    "multiple_canonicals": "medium",
    "canonical_off_site": "medium",
    "canonical_broken": "high",
    "broken_link": "high",
    "no_sitemap": "medium",
    "not_in_sitemap": "low",
}
# Closed by a later read that knows the page's status; by one that checked the page's HTML;
# by one that read the sitemaps.
STATUS_KINDS = frozenset({"http_error", "unreachable", "redirect"})
if set(SEVERITY) != set(ISSUE_KINDS) or not set(SEVERITY.values()) <= set(SEVERITIES):
    raise RuntimeError("every issue kind needs a severity")  # pragma: no cover

ReadFacts = Callable[[bytes, str], Awaitable[PageFacts]]


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id, "system", None)


def page_key(url: str) -> str | None:
    """One page whatever its scheme or ``www.``: the host without ``www.``, then the path
    and query, as the fetcher writes them. None for an address it would refuse."""
    try:
        at = target(url)
    except FetchRefusedError:
        return None
    return f"{at.host.removeprefix('www.')}{at.raw_path.decode('ascii', errors='replace')}"


def _canonical_url(url: str) -> str | None:
    try:
        return target(url).url
    except FetchRefusedError:
        return None


@dataclass(frozen=True)
class Found:
    kind: str
    url: str
    detail: str
    subject: str | None = None

    @property
    def severity(self) -> str:
        return SEVERITY[self.kind]

    @property
    def key(self) -> str:
        # An unlisted page is one issue however many pages link to it.
        where = "" if self.kind == "not_in_sitemap" else self.url
        text = f"{self.kind}\n{where}\n{self.subject or ''}"
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Read:
    """What one read of the site stored, as the checks need it."""

    domain: str
    home: str
    sitemap_read: bool
    # Every page key the sitemaps listed, or None when no list was kept.
    listed: set[str] | None
    # The pages whose status is known (captured, answered an error, unreachable), and those
    # whose HTML was checked, by page key.
    answered: set[str] = field(default_factory=set)
    audited: set[str] = field(default_factory=set)
    unread: int = 0
    # Page key → what went wrong, for pages that answered an error or could not be read.
    errors: dict[str, str] = field(default_factory=dict)
    # Address read → its facts, in reading order; and where a listed address went.
    pages: dict[str, PageFacts] = field(default_factory=dict)
    found: list[Found] = field(default_factory=list)


def _status_issues(
    rows: Sequence[tuple[ResearchCapture, ResearchSource | None]], read: Read
) -> None:
    for capture, source in rows:
        key = page_key(capture.url)
        if key is None:
            continue
        if capture.status == "refused" and capture.reason == "http_status":
            code = capture.detail or "an error"
            read.answered.add(key)
            read.errors[key] = f"answered {code}"
            read.found.append(Found("http_error", capture.url, f"The page answered {code}."))
        elif capture.status == "failed":
            why = capture.detail or capture.reason or "unreachable"
            read.answered.add(key)
            read.errors[key] = "could not be read"
            read.found.append(
                Found(
                    "unreachable",
                    capture.url,
                    f"The page could not be read after several tries ({why}).",
                )
            )
        elif capture.status == "captured" and source is not None:
            read.answered.add(key)
            final_key = page_key(source.url or capture.url)
            if final_key is not None:
                read.answered.add(final_key)
            if source.url and source.url != capture.url and capture.url != read.home:
                read.found.append(
                    Found(
                        "redirect",
                        capture.url,
                        f"The sitemap lists this address, which redirects to {source.url}. "
                        "List the final address instead.",
                        subject=source.url,
                    )
                )


def _noindex(facts: PageFacts) -> str | None:
    for content in facts.robots:
        tokens = {t.strip() for t in content.split(",")}
        if "noindex" in tokens or "none" in tokens:
            return content
    return None


def _page_issues(read: Read) -> None:
    indexed: list[tuple[str, PageFacts]] = []
    for url, facts in read.pages.items():
        here = page_key(url)
        robots = _noindex(facts)
        if robots is not None:
            where = "The home page" if url == read.home else "The sitemap lists the page, but it"
            read.found.append(
                Found(
                    "noindex",
                    url,
                    f'{where} tells search engines not to index it (robots meta "{robots}").',
                )
            )
        titles = [t for t in facts.titles if t]
        if not titles:
            read.found.append(Found("missing_title", url, "The page has no title."))
        if not [d for d in facts.descriptions if d]:
            read.found.append(
                Found("missing_description", url, "The page has no meta description.")
            )
        canonical = _canonical_issues(read, url, facts)
        if robots is None and (canonical is None or page_key(canonical) == here):
            indexed.append((url, facts))
        for link in facts.links:
            target_key = page_key(link)
            if target_key is not None and target_key in read.errors and target_key != here:
                read.found.append(
                    Found(
                        "broken_link",
                        url,
                        f"The page links to {link}, which {read.errors[target_key]}.",
                        subject=link,
                    )
                )
    _duplicates(read, indexed, "duplicate_title", lambda f: f.titles, "title")
    _duplicates(read, indexed, "duplicate_description", lambda f: f.descriptions, "description")


def _canonical_issues(read: Read, url: str, facts: PageFacts) -> str | None:
    """Records the page's canonical issues; returns its canonical when it has one."""
    found = list(dict.fromkeys(c for c in facts.canonicals if c))
    if not found:
        read.found.append(Found("missing_canonical", url, "The page names no canonical address."))
        return None
    if len(found) > 1:
        read.found.append(
            Found(
                "multiple_canonicals",
                url,
                f"The page names {len(found)} canonical addresses; search engines may ignore them.",
            )
        )
    canonical = found[0]
    at = _canonical_url(canonical)
    if at is None or not same_site(urlsplit(at).hostname or "", read.domain):
        read.found.append(
            Found(
                "canonical_off_site",
                url,
                f"The canonical address {canonical} is not on this site.",
                subject=canonical,
            )
        )
        return canonical
    key = page_key(at)
    if key is not None and key in read.errors:
        read.found.append(
            Found(
                "canonical_broken",
                url,
                f"The canonical address {canonical} {read.errors[key]}.",
                subject=canonical,
            )
        )
    return at


def _duplicates(
    read: Read,
    pages: Sequence[tuple[str, PageFacts]],
    kind: str,
    values: Callable[[PageFacts], list[str]],
    what: str,
) -> None:
    groups: dict[str, list[str]] = defaultdict(list)
    shown: dict[str, str] = {}
    for url, facts in pages:
        first = next((v for v in values(facts) if v), None)
        if first is None:
            continue
        groups[first.casefold()].append(url)
        shown.setdefault(first.casefold(), first)
    for text, urls in groups.items():
        if len(urls) < 2:
            continue
        others = len(urls) - 1
        pages_word = "page" if others == 1 else "pages"
        for url in urls:
            read.found.append(
                Found(kind, url, f'Same {what} as {others} other {pages_word}: "{shown[text]}"')
            )


def _sitemap_issues(read: Read) -> None:
    if not read.sitemap_read:
        read.found.append(
            Found(
                "no_sitemap",
                read.home,
                "No sitemap was found (robots.txt names none and /sitemap.xml is not one), so "
                "search engines find pages only through links.",
            )
        )
        return
    if read.listed is None:
        return
    unlisted: dict[str, tuple[str, str]] = {}
    for url, facts in read.pages.items():
        for link in facts.links:
            at = _canonical_url(link)
            if at is None:
                continue
            parts = urlsplit(at)
            key = page_key(at)
            if (
                key is None
                or parts.query
                or not same_site(parts.hostname or "", read.domain)
                or is_file(parts.path)
                or key in read.listed
                or key in read.errors
            ):
                continue
            unlisted.setdefault(key, (at, url))
    for at, on in unlisted.values():
        read.found.append(
            Found(
                "not_in_sitemap",
                on,
                f"{at} is linked from the site but not listed in its sitemaps.",
                subject=at,
            )
        )


def check(read: Read) -> list[Found]:
    """Every issue the read shows, in a fixed order (by kind, page, subject)."""
    _page_issues(read)
    _sitemap_issues(read)
    order = {kind: n for n, kind in enumerate(ISSUE_KINDS)}
    unique = {f.key: f for f in read.found}
    return sorted(unique.values(), key=lambda f: (order[f.kind], f.url, f.subject or ""))


async def _load(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    org_id: UUID,
    site_read_id: UUID,
    read_facts: ReadFacts,
    beat: Callable[[], None] | None,
) -> tuple[ResearchSiteRead, Read]:
    async with tenant_session(_system(org_id), maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id)
        if row is None:
            raise not_found("site read")
        found = await session.execute(
            select(ResearchCapture, ResearchSource)
            .outerjoin(
                ResearchSource,
                (ResearchSource.organization_id == ResearchCapture.organization_id)
                & (ResearchSource.id == ResearchCapture.source_id),
            )
            .where(ResearchCapture.site_read_id == site_read_id)
            .order_by(ResearchCapture.created_at, ResearchCapture.id)
        )
        rows = [(capture, source) for capture, source in found]
        session.expunge_all()
    listed: set[str] | None = None
    if row.listed_storage_key:
        body = await store.read(row.listed_storage_key, MAX_LISTED_BYTES)
        listed = {k for k in (page_key(u) for u in body.decode("utf-8").splitlines()) if k}
    read = Read(
        domain=row.domain,
        home=f"https://{row.domain}/",
        sitemap_read=bool(row.sitemaps),
        listed=listed,
    )
    _status_issues(rows, read)
    for capture, source in rows:
        if beat is not None:
            beat()
        key = (source.snapshot_storage_key if source is not None else None) or ""
        if capture.status != "captured" or source is None or not key.endswith(".html"):
            read.unread += 1
            continue
        try:
            body = await store.read(key, MAX_BYTES)
            facts = await read_facts(body, source.url or capture.url)
        except FactsError:
            read.unread += 1
            continue
        url = source.url or capture.url
        read.pages.setdefault(url, facts)
        page = page_key(url)
        if page is not None:
            read.audited.add(page)
    return row, read


def _closable(issue: SiteAuditIssue, read: Read, truncated: set[str]) -> bool:
    if issue.kind in truncated:
        return False
    if issue.kind == "no_sitemap":
        return True
    if issue.kind == "not_in_sitemap":
        if not read.sitemap_read or read.listed is None:
            return False
        subject = page_key(issue.subject or "")
        return page_key(issue.url) in read.audited or (
            subject is not None and subject in read.listed
        )
    seen = read.answered if issue.kind in STATUS_KINDS else read.audited
    return page_key(issue.url) in seen


def _limited(found: Iterable[Found]) -> tuple[list[Found], set[str]]:
    kept: list[Found] = []
    count: dict[str, int] = defaultdict(int)
    truncated: set[str] = set()
    for f in found:
        count[f.kind] += 1
        if count[f.kind] > MAX_PER_KIND:
            truncated.add(f.kind)
            continue
        kept.append(f)
    return kept, truncated


async def audit_read(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    org_id: UUID,
    site_read_id: UUID,
    *,
    read_facts: ReadFacts = page_facts.read,
    beat: Callable[[], None] | None = None,
) -> SiteAudit | None:
    """Audits the brand's active site at the read's domain from a finished read. Run again
    for the same read, it returns the audit it made. None when the read is not finished,
    the brand has no active site there, or the site has an audit from a newer read."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchSiteRead, site_read_id)
        if row is None:
            raise not_found("site read")
        if row.status != "read" or row.finished_at is None:
            return None
        site = await _site_for(session, row)
        if site is None:
            return None
        done = await session.scalar(
            select(SiteAudit).where(
                SiteAudit.site_id == site.id, SiteAudit.site_read_id == site_read_id
            )
        )
        if done is not None:
            return done
    row, read = await _load(maker, store, org_id, site_read_id, read_facts, beat)
    found, truncated = _limited(check(read))
    async with tenant_session(ctx, maker) as session:
        site = await _site_for(session, row, lock=True)
        if site is None:
            return None
        done = await session.scalar(
            select(SiteAudit).where(
                SiteAudit.site_id == site.id, SiteAudit.site_read_id == site_read_id
            )
        )
        if done is not None:
            return done
        newer = await session.scalar(
            select(SiteAudit.id)
            .where(SiteAudit.site_id == site.id, SiteAudit.read_finished_at > row.finished_at)
            .limit(1)
        )
        if newer is not None:
            return None
        return await _record(session, ctx, site, row, read, found, truncated)


async def _site_for(
    session: AsyncSession, row: ResearchSiteRead, *, lock: bool = False
) -> Site | None:
    query = select(Site).where(
        Site.brand_id == row.brand_id, Site.domain == row.domain, Site.status == "active"
    )
    if lock:
        query = query.with_for_update()
    found: Site | None = await session.scalar(query)
    return found


async def _record(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    row: ResearchSiteRead,
    read: Read,
    found: list[Found],
    truncated: set[str],
) -> SiteAudit:
    finished = row.finished_at or datetime.now(UTC)
    now = datetime.now(UTC)
    made = SiteAudit(
        organization_id=site.organization_id,
        brand_id=site.brand_id,
        site_id=site.id,
        site_read_id=row.id,
        read_finished_at=finished,
        pages_audited=len(read.pages),
        pages_unread=read.unread,
        sitemap_read=read.sitemap_read,
        found=len(found),
        opened=0,
        fixed=0,
        truncated=sorted(truncated),
    )
    session.add(made)
    await session.flush()
    open_rows = await session.scalars(
        select(SiteAuditIssue)
        .where(SiteAuditIssue.site_id == site.id, SiteAuditIssue.status == "open")
        .order_by(SiteAuditIssue.created_at, SiteAuditIssue.id)
        .with_for_update()
    )
    existing = {issue.key: issue for issue in open_rows}
    for f in found:
        issue = existing.pop(f.key, None)
        if issue is not None:
            issue.detail, issue.severity, issue.last_audit_id = _cut(f.detail), f.severity, made.id
            continue
        made.opened += 1
        session.add(
            SiteAuditIssue(
                organization_id=site.organization_id,
                brand_id=site.brand_id,
                site_id=site.id,
                kind=f.kind,
                severity=f.severity,
                url=f.url,
                subject=f.subject,
                detail=_cut(f.detail),
                key=f.key,
                status="open",
                first_audit_id=made.id,
                last_audit_id=made.id,
            )
        )
    for issue in existing.values():
        if _closable(issue, read, truncated):
            issue.status, issue.fixed_audit_id, issue.fixed_at = "fixed", made.id, now
            made.fixed += 1
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.site_audited",
        "site_audit",
        made.id,
        {
            "site_id": str(site.id),
            "site_read_id": str(row.id),
            "pages_audited": made.pages_audited,
            "found": made.found,
            "opened": made.opened,
            "fixed": made.fixed,
        },
    )
    return made


def _cut(text: str) -> str:
    return text if len(text) <= MAX_DETAIL else text[: MAX_DETAIL - 1] + "…"


# --- reading ------------------------------------------------------------------------------


async def audits(session: AsyncSession, site_id: UUID, limit: int = 10) -> list[SiteAudit]:
    rows = await session.scalars(
        select(SiteAudit)
        .where(SiteAudit.site_id == site_id)
        .order_by(SiteAudit.read_finished_at.desc(), SiteAudit.id.desc())
        .limit(limit)
    )
    return list(rows)


async def issues(
    session: AsyncSession, site_id: UUID, status: str = "open", limit: int = 500
) -> list[SiteAuditIssue]:
    rows = await session.scalars(
        select(SiteAuditIssue).where(
            SiteAuditIssue.site_id == site_id, SiteAuditIssue.status == status
        )
    )
    order = {kind: n for n, kind in enumerate(ISSUE_KINDS)}
    rank = {s: n for n, s in enumerate(SEVERITIES)}
    found = sorted(
        rows, key=lambda i: (rank[i.severity], order[i.kind], i.url, i.subject or "", str(i.id))
    )
    return found[:limit]
