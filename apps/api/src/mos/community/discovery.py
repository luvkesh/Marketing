"""Finding threads in the communities the brand watches (backlog 6.8.2).

A person (or, later, a schedule) asks for a source to be read. Its reader returns public
threads; each is kept once per source and platform id, and scored in code from the brand's
topics (``mos.community.relevance``). A thread read again updates its engagement and when
it was seen, nothing else. Web results (a search API's snippets) may have their page read
for the full text, through the research fetcher, which reads robots.txt first and fetches
nothing it disallows (RFC 9309); a refused page keeps the snippet and says why. Nothing is
posted anywhere.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community import relevance
from mos.community.models import (
    INTENTS,
    MAX_THREAD_TEXT,
    THREAD_STATUSES,
    CommunitySource,
    CommunityThread,
)
from mos.community.sources import get as get_source
from mos.connectors.discovery import DiscoveryQuery, FoundThread, readers
from mos.connectors.sdk import ConnectorError, Realm
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.knowledge.extract import ExtractError, extract
from mos.research.fetch import FetchRefusedError, FetchUnavailableError, Page

MAX_DAYS = 30


class Pages(Protocol):
    """Reads one public page, refusing what robots.txt disallows (``PageFetcher``)."""

    async def fetch(self, url: str) -> Page: ...


@dataclass(frozen=True)
class Found:
    new: int
    known: int
    pages_read: int
    pages_refused: int


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


async def _page_text(pages: Pages, url: str) -> tuple[str | None, str | None]:
    """The page's text, or why it was not read."""
    try:
        page = await pages.fetch(url)
    except FetchRefusedError as e:
        if e.code == "robots_txt":
            return None, "robots.txt does not allow reading this page"
        return None, f"not read: {e.code}"
    except FetchUnavailableError as e:
        return None, f"not read now: {e.code}"
    try:
        extracted = await extract(page.body, page.media_type)
    except ExtractError as e:
        return None, f"not read: {e.code}"
    text = "\n".join(s.text for s in extracted.segments).strip()
    return (text or None), (None if text else "the page has no text")


async def discover(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    source_id: UUID,
    *,
    days: int = 7,
    pages: Pages | None = None,
) -> Found:
    if not 1 <= days <= MAX_DAYS:
        raise ProblemError(422, "validation_failed", f"days must be 1 to {MAX_DAYS}")
    source = await get_source(session, brand_id, source_id)
    if source.status != "active":
        raise ProblemError(409, "source_paused", "the source is paused")
    reader = readers().get(source.reader)
    if reader is None:
        raise ProblemError(409, "no_read_connector", f"reader {source.reader} is not offered")
    realm: Realm = "demo" if source.data_realm == "demo" else "live"
    now = datetime.now(UTC)
    try:
        threads = await reader.find(
            DiscoveryQuery(source.place, tuple(source.terms), now - timedelta(days=days), realm)
        )
    except ConnectorError as e:
        raise ProblemError(502, "read_failed", f"{reader.profile.name}: {e}") from None
    unique = list({t.platform_ref: t for t in threads}.values())
    result = await _keep(session, source, unique, now, pages)
    data = {
        "reader": source.reader,
        "days": days,
        "new": result.new,
        "known": result.known,
        "pages_read": result.pages_read,
        "pages_refused": result.pages_refused,
    }
    await audit.record(session, ctx, "community.threads.found", "community_source", source.id, data)
    return result


async def _keep(
    session: AsyncSession,
    source: CommunitySource,
    threads: Sequence[FoundThread],
    now: datetime,
    pages: Pages | None,
) -> Found:
    refs = [t.platform_ref for t in threads]
    known = {
        row.platform_ref: row
        for row in await session.scalars(
            select(CommunityThread)
            .where(CommunityThread.source_id == source.id, CommunityThread.platform_ref.in_(refs))
            .with_for_update()
        )
    }
    topics = await relevance.topics(session, source.brand_id, list(source.terms))
    new = read = refused = 0
    for t in threads:
        row = known.get(t.platform_ref)
        if row is not None:
            row.engagement = dict(t.engagement)
            row.last_seen_at = now
            continue
        text, note = t.text, None
        page_read = False
        if pages is not None and source.platform == "web":
            page, note = await _page_text(pages, t.url)
            if page is not None:
                text, page_read = page, True
                read += 1
            elif note and note.startswith("robots.txt"):
                refused += 1
        scored = relevance.score(topics, t.title, text)
        session.add(
            CommunityThread(
                id=uuid7(),
                organization_id=source.organization_id,
                brand_id=source.brand_id,
                source_id=source.id,
                platform=source.platform,
                platform_ref=t.platform_ref[:200],
                url=t.url[:1000],
                title=_clip(t.title, 500),
                text=_clip(text, MAX_THREAD_TEXT),
                author_handle=_clip(t.author_handle, 200),
                posted_at=t.posted_at,
                engagement=dict(t.engagement),
                first_seen_at=now,
                last_seen_at=now,
                page_read=page_read,
                page_note=note[:300] if note else None,
                relevance=scored.relevance,
                intent=scored.intent,
                matched=list(scored.matched),
                score_rule=relevance.RULE,
                status="new",
                data_realm=source.data_realm,
            )
        )
        new += 1
    await session.flush()
    return Found(new, len(known), read, refused)


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    source_id: UUID | None = None,
    intent: str | None = None,
    status: str | None = None,
    min_relevance: int = 0,
    limit: int = 200,
) -> list[CommunityThread]:
    """Most relevant first, then newest."""
    query = select(CommunityThread).where(
        CommunityThread.brand_id == brand_id, CommunityThread.relevance >= min_relevance
    )
    if source_id is not None:
        query = query.where(CommunityThread.source_id == source_id)
    if intent is not None:
        if intent not in INTENTS:
            raise ProblemError(422, "validation_failed", f"unknown intent {intent!r}")
        query = query.where(CommunityThread.intent == intent)
    if status is not None:
        if status not in THREAD_STATUSES:
            raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
        query = query.where(CommunityThread.status == status)
    query = query.order_by(
        CommunityThread.relevance.desc(), CommunityThread.posted_at.desc(), CommunityThread.id
    ).limit(limit)
    return list(await session.scalars(query))


async def get(session: AsyncSession, brand_id: UUID, thread_id: UUID) -> CommunityThread:
    row = await session.get(CommunityThread, thread_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("thread")
    return row


async def set_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, thread_id: UUID, status: str
) -> CommunityThread:
    """A person dismisses a thread, or puts it back."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person decides about a thread")
    if status not in THREAD_STATUSES:
        raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
    row = await session.get(CommunityThread, thread_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("thread")
    before = row.status
    row.status = status
    await session.flush()
    if before != status:
        await audit.record(
            session,
            ctx,
            "community.thread.decided",
            "community_thread",
            row.id,
            {"before": before, "status": status},
        )
    return row
