"""Internal links to a new page (backlog 6.10.1).

Once a new page is published and verified, code proposes links to it from other pages of
the same site: right after the publish, in the same attempt (as the follow-ups of 6.9.4
are), and again whenever a person asks. Nothing here changes the site. A person makes a
proposal a site change draft (an update of the source page) in their own name, which is
checked, reviewed by someone else and published through the Action Gateway like any other
change (``mos.website.changes``, ``mos.website.publishing``).

How a source page is chosen, all in code from the pages' text as the CMS returns it:

- it is live, of a kind the product may change, not the new page itself, and no protected
  zone covers it;
- it does not link to the new page already;
- its title, headings (H1 to H3) and description share at least one term with the new
  page's title, headings and description (lower case, common words left out, a plural ``s``
  dropped); the shared terms are its score;
- a phrase of the new page's title or headings (one to six words, neither starting nor
  ending with a common word) appears verbatim in its text, outside links, headings, code
  and form controls. The longest phrase wins; it becomes the anchor text, as written in the
  source page.

At most ``MAX_LINKS_PER_PAGE`` proposals are open (proposed or drafted) per new page, the
highest scores first. A source page a person dismissed or drafted is not proposed again.
When a person drafts one, the source page is read again: the anchor text must still be
there verbatim and the page must not link to the new page yet, or the draft is refused. A
proposal never supersedes another change to the source page that is open or on its way.
"""

import html
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Final, cast
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import Account, Connector, ConnectorError, PageRead, SiteConnector, Website
from mos.core import page_refs, site_paths
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.website import changes, sites, zones
from mos.website.models import (
    CHANGE_OPEN,
    IN_FLIGHT,
    LINK_OPEN,
    MAX_LINKS_PER_PAGE,
    Site,
    SiteChange,
    SiteLinkProposal,
)

MAX_ANCHOR_WORDS: Final = 6
MAX_ANCHOR: Final = 200
MAX_CONTEXT: Final = 400
CONTEXT_CHARS: Final = 120
MAX_TERM: Final = 60
MAX_NOTE: Final = 500
# Text inside these never becomes a link: links already, headings, code, form controls.
NO_LINK: Final = frozenset(
    {"a", "h1", "h2", "h3", "h4", "h5", "h6", "script", "style", "code", "pre", "button"}
    | {"label", "select", "option", "textarea", "title", "svg"}
)
HEADINGS: Final = frozenset({"h1", "h2", "h3"})
# Common English words: never a shared term, never the first or last word of an anchor.
_COMMON: Final = """a about after all also an and any are as at be been before but by can could do
does for from get go has have how i if in into is it its just more most my no not of on one or
our out over so some such than that the their them then there these they this those to up us
very was we were what when where which who why will with you your"""
STOPWORDS: Final = frozenset(_COMMON.split())
_WORD: Final = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*")
_TERM: Final = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class Segment:
    """A run of the body's text where a link may go: its offset in the body and its text,
    exactly as written there."""

    start: int
    text: str


@dataclass(frozen=True)
class Body:
    segments: tuple[Segment, ...]
    headings: tuple[str, ...]
    hrefs: tuple[str, ...]


@dataclass(frozen=True)
class Anchor:
    text: str
    start: int
    end: int
    context: str


@dataclass(frozen=True)
class Target:
    """The new page: its path on the site, the terms of its topic and the phrases that may
    become anchor text."""

    path: str
    terms: frozenset[str]
    phrases: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Found:
    page: PageRead
    path: str
    anchor: Anchor
    shared: tuple[str, ...]


class _Reader(HTMLParser):
    """Finds where text sits in the body without running or fetching anything. Character
    references are kept as written, so every segment is the body's own text."""

    def __init__(self, body: str) -> None:
        super().__init__(convert_charrefs=False)
        self.body = body
        self.lines = [0]
        self.lines.extend(i + 1 for i, c in enumerate(body) if c == "\n")
        self.open: Counter[str] = Counter()
        self.segments: list[Segment] = []
        self.heading: list[str] = []
        self.headings: list[str] = []
        self.hrefs: list[str] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name == "a":
            href = next((v for k, v in attrs if k.lower() == "href" and v), None)
            if href:
                self.hrefs.append(href)
        if name in HEADINGS and not any(self.open[h] for h in HEADINGS):
            self.heading = []
        if name in NO_LINK:
            self.open[name] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if self.open[name]:
            self.open[name] -= 1
            if name in HEADINGS and not any(self.open[h] for h in HEADINGS):
                self.headings.append(" ".join("".join(self.heading).split()))

    def handle_data(self, data: str) -> None:
        if any(self.open[h] for h in HEADINGS):
            self.heading.append(data)
        if any(self.open.values()):
            return
        start = self._offset()
        if self.body[start : start + len(data)] == data and data.strip():
            self.segments.append(Segment(start, data))

    def handle_entityref(self, name: str) -> None:
        if any(self.open[h] for h in HEADINGS):
            self.heading.append(html.unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        if any(self.open[h] for h in HEADINGS):
            self.heading.append(html.unescape(f"&#{name};"))


def read(body: str) -> Body:
    reader = _Reader(body)
    reader.feed(body)
    reader.close()
    return Body(tuple(reader.segments), tuple(reader.headings), tuple(reader.hrefs))


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def terms(*texts: str) -> frozenset[str]:
    """The topic terms of these texts: lower case, common and short words left out."""
    found = (_stem(w) for t in texts for w in _TERM.findall(t.lower()))
    return frozenset(w for w in found if len(w) >= 3 and w not in STOPWORDS and len(w) <= MAX_TERM)


def _topic(fields: Mapping[str, str], body: Body) -> frozenset[str]:
    keys = ("title", "meta_title", "meta_description")
    return terms(*(fields.get(k) or "" for k in keys), *body.headings)


def phrases(*texts: str) -> tuple[tuple[str, ...], ...]:
    """Runs of one to six words of these texts that neither start nor end with a common
    word, longest first, each once."""
    seen: dict[tuple[str, ...], None] = {}
    for text in texts:
        words = _WORD.findall(text)
        for size in range(min(MAX_ANCHOR_WORDS, len(words)), 0, -1):
            for i in range(len(words) - size + 1):
                gram = tuple(words[i : i + size])
                if gram[0].lower() in STOPWORDS or gram[-1].lower() in STOPWORDS:
                    continue
                if len(" ".join(gram)) < 3 or not terms(*gram):
                    continue
                seen.setdefault(tuple(w.lower() for w in gram), None)
    return tuple(sorted(seen, key=lambda g: (-len(g), -len(" ".join(g)))))


def _pattern(words: Sequence[str], flags: int = re.IGNORECASE) -> re.Pattern[str]:
    joined = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w){joined}(?!\w)", flags)


def _context(segment: Segment, start: int, end: int) -> str:
    text = segment.text
    left = max(0, start - CONTEXT_CHARS)
    right = min(len(text), end + CONTEXT_CHARS)
    shown = " ".join(html.unescape(text[left:right]).split())
    return shown[:MAX_CONTEXT]


def _at(segment: Segment, match: re.Match[str]) -> Anchor:
    return Anchor(
        text=match.group(0),
        start=segment.start + match.start(),
        end=segment.start + match.end(),
        context=_context(segment, match.start(), match.end()),
    )


def find_anchor(body: Body, wanted: Sequence[tuple[str, ...]]) -> Anchor | None:
    """The longest of these phrases found in the body's linkable text, at its first place."""
    for gram in wanted:
        pattern = _pattern(gram)
        for segment in body.segments:
            match = pattern.search(segment.text)
            if match is not None and len(match.group(0)) <= MAX_ANCHOR:
                return _at(segment, match)
    return None


def anchor_at(body: Body, text: str) -> Anchor | None:
    """Where this exact anchor text first sits in the body's linkable text, or None."""
    pattern = _pattern(text.split(), 0)
    for segment in body.segments:
        match = pattern.search(segment.text)
        if match is not None and match.group(0) == text:
            return _at(segment, match)
    return None


def links_to(body: Body, base_url: str, source_path: str, target_path: str) -> bool:
    """Whether a link of the body points to the target path on the site."""
    origin = urlsplit(base_url)
    page = base_url.rstrip("/") + source_path
    for href in body.hrefs:
        try:
            url = urlsplit(page_refs.join(page, href))
            if url.netloc.lower() != origin.netloc.lower():
                continue
            if site_paths.normalize(url.path or "/") == target_path:
                return True
        except (ValueError, site_paths.PathError):
            continue
    return False


def linked(body: str, anchor: Anchor, href: str) -> str:
    """The body with the anchor text made a link to ``href``."""
    opening = f'<a href="{html.escape(href, quote=True)}">'
    return (
        body[: anchor.start]
        + opening
        + body[anchor.start : anchor.end]
        + "</a>"
        + body[anchor.end :]
    )


def target_of(row: SiteChange) -> Target:
    body = read(row.fields.get("body", ""))
    texts = [row.fields.get(k) or "" for k in ("title", "meta_title")]
    return Target(
        path=row.path,
        terms=_topic(row.fields, body) | terms(*(row.slug or "").split("-")),
        phrases=phrases(*texts, *body.headings),
    )


def _path(page: PageRead) -> str | None:
    try:
        return site_paths.normalize(page.path)
    except site_paths.PathError:
        return None


def candidates(
    target: Target,
    pages: Sequence[PageRead],
    every: tuple[zones.Zone, ...],
    website: Website,
    base_url: str,
    *,
    skip: frozenset[str] = frozenset(),
    limit: int = MAX_LINKS_PER_PAGE,
) -> list[Found]:
    """The source pages for links to the target, best first: most shared terms, then the
    longest anchor, then by path."""
    found: list[Found] = []
    for page in pages:
        path = _path(page)
        if path is None or path == target.path or path in skip or page.status != "live":
            continue
        if page.kind not in website.kinds or zones.protecting(every, page.kind, path):
            continue
        body = read(page.fields.get("body") or "")
        if links_to(body, base_url, path, target.path):
            continue
        shared = target.terms & _topic(page.fields, body)
        if not shared:
            continue
        anchor = find_anchor(body, target.phrases)
        if anchor is None:
            continue
        found.append(Found(page, path, anchor, tuple(sorted(shared))))
    found.sort(key=lambda f: (-len(f.shared), -len(f.anchor.text.split()), f.path))
    return found[: max(limit, 0)]


# --- stored proposals --------------------------------------------------------------------


async def live_target(session: AsyncSession, site: Site, change_id: UUID) -> SiteChange:
    """The site's new page, published and verified, or 404 / 409."""
    row = await changes.get(session, site.brand_id, change_id)
    if row.site_id != site.id:
        raise not_found("site change")
    if row.kind != "new" or row.status != "published" or row.verified_at is None:
        raise ProblemError(
            409,
            "not_a_live_new_page",
            "links are proposed to a new page once it is published and verified",
        )
    return row


async def listed(session: AsyncSession, row: SiteChange) -> list[SiteLinkProposal]:
    """A new page's proposals, by number."""
    found = await session.scalars(
        select(SiteLinkProposal)
        .where(SiteLinkProposal.site_change_id == row.id)
        .order_by(SiteLinkProposal.number, SiteLinkProposal.id)
    )
    return list(found)


async def propose(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    row: SiteChange,
    *,
    credentials: CredentialAccess | None = None,
) -> list[SiteLinkProposal]:
    """Reads the site's pages from its CMS and proposes links to the new page. Proposals
    still waiting for a person are replaced (stale); drafted and dismissed ones stay, and
    their source pages are not proposed again."""
    account, website = await changes.cms(session, site)
    every = await sites.zones_of(session, site)

    async def listing(connector: Connector, acct: Account) -> tuple[PageRead, ...]:
        return await cast("SiteConnector", connector).pages(acct)

    pages = await integrations.read(session, ctx, account, listing, credentials=credentials)
    before = await listed(session, row)
    waiting = [p for p in before if p.status == "proposed"]
    for p in waiting:
        p.status = "stale"
    await session.flush()
    kept = [p for p in before if p.status in LINK_OPEN]
    skip = frozenset(p.source_path for p in before if p.status in ("drafted", "dismissed"))
    found = candidates(
        target_of(row),
        pages,
        every,
        website,
        site.base_url,
        skip=skip,
        limit=MAX_LINKS_PER_PAGE - len(kept),
    )
    number = max((p.number for p in before), default=-1) + 1
    for i, f in enumerate(found):
        session.add(
            SiteLinkProposal(
                id=uuid7(),
                organization_id=row.organization_id,
                brand_id=row.brand_id,
                site_id=site.id,
                site_change_id=row.id,
                number=number + i,
                source_ref=f.page.ref[:200],
                source_kind=f.page.kind[:40],
                source_path=f.path,
                source_title=(f.page.fields.get("title") or "")[:300],
                source_version=f.page.version[:200],
                anchor_text=f.anchor.text,
                context=f.anchor.context,
                href=row.path,
                shared_terms=list(f.shared),
                score=len(f.shared),
                status="proposed",
                asked_by=ctx.user_id if ctx.actor_type == "user" else None,
                data_realm=site.data_realm,
            )
        )
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.link_proposals_made",
        "site_change",
        row.id,
        {
            "site_id": str(site.id),
            "pages_read": len(pages),
            "proposed": len(found),
            "replaced": len(waiting),
            "sources": [f.path for f in found],
        },
    )
    return await listed(session, row)


async def after_publish(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    row: SiteChange,
    credentials: CredentialAccess | None = None,
) -> None:
    """Proposes links to a new page just published and verified. A proposal that cannot be
    made (the CMS could not be read, say) never undoes the page: it is audited and a person
    can ask again."""
    if row.kind != "new":
        return
    try:
        async with session.begin_nested():
            await propose(session, ctx, site, row, credentials=credentials)
    except (ProblemError, ConnectorError) as exc:
        reason = exc.code if isinstance(exc, ProblemError) else type(exc).__name__
        await audit.record(
            session,
            ctx,
            "website.link_proposals_failed",
            "site_change",
            row.id,
            {"site_id": str(site.id), "reason": reason},
        )


async def _waiting(session: AsyncSession, row: SiteChange, number: int) -> SiteLinkProposal:
    proposal = await session.scalar(
        select(SiteLinkProposal)
        .where(SiteLinkProposal.site_change_id == row.id, SiteLinkProposal.number == number)
        .with_for_update()
    )
    if proposal is None:
        raise not_found("link proposal")
    if proposal.status != "proposed":
        raise ProblemError(409, "already_decided", f"this proposal is {proposal.status}")
    return proposal


async def _other_change(session: AsyncSession, site: Site, path: str) -> bool:
    found = await session.scalar(
        select(func.count())
        .select_from(SiteChange)
        .where(
            SiteChange.site_id == site.id,
            SiteChange.path == path,
            SiteChange.status.in_((*CHANGE_OPEN, *IN_FLIGHT)),
        )
    )
    return bool(found)


async def draft(
    session: AsyncSession, ctx: OrgContext, site: Site, change_id: UUID, number: int
) -> tuple[SiteLinkProposal, SiteChange]:
    """Makes the proposal a site change draft of its source page in the person's name: the
    page as the CMS returns it now, with the anchor text made a link to the new page."""
    who = changes.person(ctx)
    row = await live_target(session, site, change_id)
    proposal = await _waiting(session, row, number)
    if proposal.href != row.path:
        raise ProblemError(409, "target_moved", "the new page's address changed; ask again")
    if await _other_change(session, site, proposal.source_path):
        raise ProblemError(
            409,
            "change_open",
            "the page has another change open or on its way; finish or reject it first",
        )
    account, _ = await changes.cms(session, site)
    page = await changes.read_page(session, ctx, account, proposal.source_ref)
    if _path(page) != proposal.source_path:
        raise ProblemError(409, "page_changed", "the page moved since the proposal; ask again")
    text = page.fields.get("body") or ""
    body = read(text)
    if links_to(body, site.base_url, proposal.source_path, row.path):
        raise ProblemError(409, "already_linked", "the page links to the new page already")
    anchor = anchor_at(body, proposal.anchor_text)
    if anchor is None:
        raise ProblemError(
            409,
            "anchor_missing",
            "the page no longer has the anchor text where a link can go; ask again",
        )
    change = await changes.draft(
        session,
        ctx,
        site,
        changes.ChangeIn(fields={"body": linked(text, anchor, row.path)}, page_ref=page.ref),
    )
    if (change.before or {}).get("version") != page.version:
        # The session is rolled back with this error: no draft is kept.
        raise ProblemError(409, "page_changed", "the page changed while it was drafted")
    proposal.status = "drafted"
    proposal.change_id = change.id
    proposal.decided_by = who
    proposal.decided_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.link_proposal_drafted",
        "site_change",
        row.id,
        {
            "proposal_id": str(proposal.id),
            "number": number,
            "source_path": proposal.source_path,
            "anchor_text": proposal.anchor_text,
            "change_id": str(change.id),
        },
    )
    return proposal, change


async def dismiss(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    change_id: UUID,
    number: int,
    note: str | None,
) -> SiteLinkProposal:
    who = changes.person(ctx)
    row = await changes.get(session, site.brand_id, change_id)
    if row.site_id != site.id:
        raise not_found("site change")
    proposal = await _waiting(session, row, number)
    proposal.status = "dismissed"
    proposal.decided_by = who
    proposal.decided_at = datetime.now(UTC)
    proposal.note = note.strip()[:MAX_NOTE] if note and note.strip() else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.link_proposal_dismissed",
        "site_change",
        row.id,
        {
            "proposal_id": str(proposal.id),
            "number": number,
            "source_path": proposal.source_path,
            "note": proposal.note is not None,
        },
    )
    return proposal
