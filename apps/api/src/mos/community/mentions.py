"""Unlinked brand mentions (backlog 6.10.5), found in code, drafted for a person.

Threads found in the communities the brand watches (``mos.community.discovery``) are read
again, on request, for the brand: its name, as whole words in any case, or the domain of one
of its active sites. A thread that names the brand and has no link (an ``http`` or ``https``
address) to any of those sites, or a subdomain of one, in the text read becomes a mention,
kept once per thread. Text read from a web page holds the page's words, not its links, so a
mention there may already be linked: the person checks before asking.

Each mention gets an outreach draft written in code from a fixed template: it thanks the
author, says it is the brand, and asks for a link to the brand's first active site. Nothing
is ever sent: there is no action type for it and no connector is called. A person edits the
draft, sends it where they choose (a reply, a message, an email from their own mailbox) and
says what became of it: contacted, linked or dismissed.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.mention_models import (
    MAX_DRAFT,
    MAX_EXCERPT,
    MAX_MENTION_NOTE,
    MENTION_STATUSES,
    BrandMention,
)
from mos.community.models import CommunityThread
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.tenancy.models import Brand
from mos.website.models import Site

RULE: Final = "unlinked-mention@1"
MAX_SCAN: Final = 500
CONTEXT_CHARS: Final = 150
URL: Final = re.compile(r"https?://([^\s/?#\"'<>()\[\]]+)", re.IGNORECASE)


@dataclass(frozen=True)
class Found:
    new: int
    linked: int
    scanned: int


@dataclass(frozen=True)
class Brandmarks:
    name: str
    domains: tuple[str, ...]
    link_url: str | None


def _host(netloc: str) -> str:
    host = netloc.rsplit("@", 1)[-1].split(":", 1)[0].lower().rstrip(".")
    return host


def links_to(text: str, domains: tuple[str, ...]) -> bool:
    """The text holds an address on one of the domains or a subdomain of one."""
    for m in URL.finditer(text):
        host = _host(m.group(1))
        if any(host == d or host.endswith("." + d) for d in domains):
            return True
    return False


def _phrase(phrase: str) -> re.Pattern[str] | None:
    words = [re.escape(w) for w in phrase.split()]
    if not words:
        return None
    return re.compile(r"(?<![\w.])" + r"\s+".join(words) + r"(?!\w|\.\w)", re.IGNORECASE)


def named(marks: Brandmarks, text: str) -> tuple[str, int, int] | None:
    """What names the brand first in the text, outside addresses, and where."""
    bare = URL.sub(lambda m: " " * len(m.group(0)), text)
    best: tuple[str, int, int] | None = None
    candidates = [(f"name:{marks.name}", marks.name)]
    candidates += [(f"domain:{d}", d) for d in marks.domains]
    for label, phrase in candidates:
        pattern = _phrase(phrase)
        hit = pattern.search(bare) if pattern else None
        if hit and (best is None or hit.start() < best[1]):
            best = (label[:300], hit.start(), hit.end())
    return best


def excerpt(text: str, start: int, end: int) -> str:
    a = max(0, start - CONTEXT_CHARS)
    b = min(len(text), end + CONTEXT_CHARS)
    out = " ".join(text[a:b].split())
    out = ("…" if a > 0 else "") + out + ("…" if b < len(text) else "")
    return out[:MAX_EXCERPT]


def draft_for(marks: Brandmarks, thread: CommunityThread) -> str:
    """The outreach draft, in code: it says it is the brand and asks, never presses."""
    where = f' in "{thread.title}"' if thread.title.strip() else ""
    ask = (
        f"If it helps your readers, would you consider linking to {marks.link_url} where you"
        f" mention us?"
        if marks.link_url
        else "If it helps your readers, would you consider linking to our website where you"
        " mention us?"
    )
    text = (
        f"Hi {thread.author_handle},\n\n"
        f"Thank you for mentioning {marks.name}{where}. I work on the {marks.name} team.\n\n"
        f"{ask} No worries if not.\n\n"
        f"Thanks,\nThe {marks.name} team"
    )
    return text[:MAX_DRAFT]


def _norm(text: str) -> str:
    return " ".join(text.split()).rstrip(".…!? ").casefold()


def scanned(title: str | None, text: str | None) -> str:
    """The words scanned for a mention: the title and the text, the title once when the
    text already starts with it (a thread whose text repeats its title)."""
    head, body = (title or "").strip(), (text or "").strip()
    if not head:
        return body
    if not body or _norm(body).startswith(_norm(head)):
        return body or head
    return f"{head}\n{body}"


async def brandmarks(session: AsyncSession, brand_id: UUID) -> Brandmarks:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    sites = list(
        await session.scalars(
            select(Site)
            .where(Site.brand_id == brand_id, Site.status == "active")
            .order_by(Site.created_at, Site.id)
        )
    )
    domains: list[str] = []
    for s in sites:
        for d in (s.domain, _host(urlsplit(s.base_url).netloc)):
            d = d.lower().removeprefix("www.")
            if d and d not in domains:
                domains.append(d)
    link = sites[0].base_url if sites else None
    return Brandmarks(brand.name, tuple(domains), link)


async def find(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> Found:
    """Read the brand's found threads that have no mention yet, newest first (at most
    ``MAX_SCAN``), and keep each unlinked mention once with its draft."""
    marks = await brandmarks(session, brand_id)
    done = select(BrandMention.thread_id).where(BrandMention.brand_id == brand_id)
    threads = list(
        await session.scalars(
            select(CommunityThread)
            .where(
                CommunityThread.brand_id == brand_id,
                CommunityThread.status == "new",
                CommunityThread.id.not_in(done),
            )
            .order_by(CommunityThread.posted_at.desc(), CommunityThread.id)
            .limit(MAX_SCAN)
        )
    )
    now = datetime.now(UTC)
    new = linked = 0
    for t in threads:
        body = scanned(t.title, t.text)
        hit = named(marks, body)
        if hit is None:
            continue
        if links_to(body, marks.domains):
            linked += 1
            continue
        label, start, end = hit
        row = BrandMention(
            id=uuid7(),
            organization_id=t.organization_id,
            brand_id=brand_id,
            thread_id=t.id,
            matched=label,
            excerpt=excerpt(body, start, end),
            link_url=marks.link_url,
            draft=draft_for(marks, t),
            rule=RULE,
            found_at=now,
            status="open",
            data_realm=t.data_realm,
        )
        session.add(row)
        new += 1
    await session.flush()
    result = Found(new, linked, len(threads))
    await audit.record(
        session,
        ctx,
        "community.mentions.found",
        "brand",
        brand_id,
        {"rule": RULE, "new": new, "linked": linked, "scanned": len(threads)},
    )
    return result


async def listed(
    session: AsyncSession, brand_id: UUID, *, status: str | None = None, limit: int = 200
) -> list[BrandMention]:
    """Newest first."""
    query = select(BrandMention).where(BrandMention.brand_id == brand_id)
    if status is not None:
        if status not in MENTION_STATUSES:
            raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
        query = query.where(BrandMention.status == status)
    query = query.order_by(BrandMention.found_at.desc(), BrandMention.id.desc()).limit(limit)
    return list(await session.scalars(query))


async def get(session: AsyncSession, brand_id: UUID, mention_id: UUID) -> BrandMention:
    row = await session.get(BrandMention, mention_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("mention")
    return row


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person decides about a mention")
    return ctx.user_id


async def _locked(session: AsyncSession, brand_id: UUID, mention_id: UUID) -> BrandMention:
    row = await session.get(BrandMention, mention_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("mention")
    return row


async def edit(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, mention_id: UUID, draft: str
) -> BrandMention:
    """A person rewrites the draft while the mention is open."""
    person = _person(ctx)
    text = draft.strip()
    if not text or len(text) > MAX_DRAFT:
        raise ProblemError(422, "validation_failed", f"a draft is 1 to {MAX_DRAFT} characters")
    row = await _locked(session, brand_id, mention_id)
    if row.status != "open":
        raise ProblemError(409, "mention_decided", f"the mention is {row.status}")
    row.draft = text
    row.edited_by = person
    await session.flush()
    await audit.record(
        session, ctx, "community.mention.edited", "brand_mention", row.id, {"chars": len(text)}
    )
    return row


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    mention_id: UUID,
    status: str,
    note: str | None = None,
) -> BrandMention:
    """A person says what became of it: contacted (they sent the draft themselves), linked,
    dismissed, or open again."""
    person = _person(ctx)
    if status not in MENTION_STATUSES:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    if note is not None and len(note) > MAX_MENTION_NOTE:
        raise ProblemError(422, "validation_failed", f"a note is at most {MAX_MENTION_NOTE}")
    row = await _locked(session, brand_id, mention_id)
    before = row.status
    row.status = status
    row.note = note
    if status == "open":
        row.decided_by = None
        row.decided_at = None
    else:
        row.decided_by = person
        row.decided_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community.mention.decided",
        "brand_mention",
        row.id,
        {"before": before, "status": status},
    )
    return row
