"""Reading a public web page into research (backlog 3.1.3).

A person asks for a URL (``request``); the outbox relay starts ``WebCapture``, whose worker
activity calls ``capture``: it fetches the page once (``mos.research.fetch``: robots.txt, no
private addresses, 2 MB), reads its text in the sandboxed extractor, stores both in object
storage and records a ``web_page`` source with the fetch time and a SHA-256 of the bytes.
Findings cite that snapshot, so the page is never fetched again for them. A refusal
(robots.txt, a private address, too large...) is recorded with its reason; a page that
cannot be reached is retried and then recorded as failed (``fail``). Reading a public page
changes nothing outside, so it is not an Action Gateway action.
"""

import contextlib
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectExistsError, ObjectStore
from mos.knowledge.extract import ExtractError, extract
from mos.outbox import service as outbox
from mos.research import service as svc
from mos.research.fetch import FetchRefusedError, Page, PageFetcher, target
from mos.research.models import ResearchCapture, ResearchSource

MAX_URL = 2000
# Reasons a person may see on a capture (fetch codes, plus these).
NO_TEXT = "no_text"
UNREADABLE = "unreadable"
URL_TOO_LONG = "url_too_long"


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str | None = None
    source_id: UUID | None = None


def storage_key(org_id: UUID, brand_id: UUID, capture_id: UUID, name: str) -> str:
    return f"org/{org_id}/brand/{brand_id}/research/captures/{capture_id}/{name}"


async def request(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, url: str
) -> ResearchCapture:
    """Queues a capture of ``url`` for the brand. The URL's form is checked here; whether
    it may be fetched (robots.txt, its addresses) is the worker's to find out."""
    try:
        canonical = target(url).url
    except FetchRefusedError as err:
        raise ProblemError(
            422, "url_not_allowed", "only public http(s) pages can be captured", err.code
        ) from None
    if len(canonical) > MAX_URL:
        raise ProblemError(422, "url_not_allowed", "the URL is too long", URL_TOO_LONG)
    waiting = await session.scalar(
        select(ResearchCapture.id).where(
            ResearchCapture.brand_id == brand_id,
            ResearchCapture.url == canonical,
            ResearchCapture.status == "requested",
        )
    )
    if waiting is not None:
        raise _in_progress(waiting)
    capture = ResearchCapture(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        url=canonical,
        status="requested",
        requested_by=ctx.user_id,
    )
    try:
        async with session.begin_nested():
            session.add(capture)
            await session.flush()
    except IntegrityError:  # the same page was asked for at the same moment
        raise _in_progress(None) from None
    await audit.record(
        session,
        ctx,
        "research.capture_requested",
        "research_capture",
        capture.id,
        {"brand_id": str(brand_id), "url": canonical},
    )
    await outbox.emit(
        session,
        ctx,
        "research.capture_requested",
        "research_capture",
        capture.id,
        {"brand_id": str(brand_id)},
    )
    return capture


def _in_progress(capture_id: UUID | None) -> ProblemError:
    return ProblemError(
        409,
        "capture_in_progress",
        "this page is already being captured",
        {"capture_id": str(capture_id)} if capture_id else None,
    )


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _utf8(page: Page) -> bytes:
    """The extractor reads UTF-8; a page that declares another charset is converted."""
    if page.charset in (None, "utf-8", "utf8"):
        return page.body
    try:
        return page.body.decode(page.charset, errors="replace").encode("utf-8")
    except LookupError:
        return page.body


async def capture(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    fetcher: PageFetcher,
    org_id: UUID,
    capture_id: UUID,
) -> Outcome:
    """Fetches and records one requested page. A capture that is no longer waiting is left
    as it is (and not fetched). ``FetchUnavailableError`` propagates, for a retry."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchCapture, capture_id)
        if row is None:
            raise not_found("capture")
        if row.status != "requested":
            return Outcome(row.status, row.reason, row.source_id)
        url, brand_id, requested_by = row.url, row.brand_id, row.requested_by
    try:
        page = await fetcher.fetch(url)
        if len(page.url) > MAX_URL:
            raise FetchRefusedError(URL_TOO_LONG)
        read = await extract(_utf8(page), page.media_type)
    except FetchRefusedError as err:
        return await _finish(maker, org_id, capture_id, "refused", err.code, err.detail)
    except ExtractError as err:
        return await _finish(maker, org_id, capture_id, "refused", UNREADABLE, err.code)
    text = "\n\n".join(s.text for s in read.segments).strip()
    if not text:
        return await _finish(
            maker,
            org_id,
            capture_id,
            "refused",
            NO_TEXT,
            "the page has no readable text (it may need JavaScript, which is not run)",
        )
    digest = hashlib.sha256(page.body).hexdigest()
    raw_key = storage_key(org_id, brand_id, capture_id, f"{digest}/original.{_ext(page)}")
    text_key = storage_key(org_id, brand_id, capture_id, f"{digest}/text.txt")
    for key, data, kind in (
        (raw_key, page.body, page.media_type),
        (text_key, text.encode("utf-8"), "text/plain; charset=utf-8"),
    ):
        # A retry after the database step failed finds the same bytes stored already.
        with contextlib.suppress(ObjectExistsError):
            await store.put_once(key, data, kind)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchCapture, capture_id, with_for_update=True)
        if row is None:
            raise not_found("capture")
        if row.status != "requested":
            return Outcome(row.status, row.reason, row.source_id)
        source = await svc.record_source(
            session,
            ctx,
            ResearchSource(
                organization_id=org_id,
                brand_id=brand_id,
                kind="web_page",
                max_grade=svc.GRADE_CAPS["web_page"],
                title=(read.title or page.url)[:300],
                url=page.url,
                publisher=(urlsplit(page.url).hostname or "")[:200] or None,
                retrieved_at=page.fetched_at,
                content_hash=digest,
                snapshot_storage_key=raw_key,
                text_storage_key=text_key,
                data_realm=await svc.org_realm(session, ctx),
                created_by_type="user",
                created_by_id=requested_by,
            ),
        )
        row.status = "captured"
        row.source_id = source.id
        row.finished_at = datetime.now(UTC)
        await audit.record(
            session,
            ctx,
            "research.page_captured",
            "research_capture",
            capture_id,
            {
                "brand_id": str(brand_id),
                "url": page.url,
                "source_id": str(source.id),
                "bytes": len(page.body),
                "sha256": digest,
                "text_truncated": read.truncated,
            },
        )
        return Outcome("captured", None, source.id)


def _ext(page: Page) -> str:
    return "html" if page.media_type == "text/html" else "txt"


async def fail(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    capture_id: UUID,
    reason: str,
    detail: str | None = None,
) -> Outcome:
    """Records that the page could not be reached after retries."""
    return await _finish(maker, org_id, capture_id, "failed", reason, detail)


async def _finish(
    maker: async_sessionmaker[AsyncSession],
    org_id: UUID,
    capture_id: UUID,
    status: str,
    reason: str,
    detail: str | None,
) -> Outcome:
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        row = await session.get(ResearchCapture, capture_id, with_for_update=True)
        if row is None:
            raise not_found("capture")
        if row.status != "requested":
            return Outcome(row.status, row.reason, row.source_id)
        row.status = status
        row.reason = reason[:40]
        row.detail = detail[:500] if detail else None
        row.finished_at = datetime.now(UTC)
        await audit.record(
            session,
            ctx,
            f"research.capture_{status}",
            "research_capture",
            capture_id,
            {"brand_id": str(row.brand_id), "url": row.url, "reason": row.reason},
        )
        return Outcome(status, row.reason)


async def snapshot_url(
    session: AsyncSession,
    store: ObjectStore,
    brand_id: UUID,
    source_id: UUID,
    form: str,
    ttl_seconds: int,
) -> str:
    """A short-lived link to a captured page: its text, or the bytes as fetched. Both are
    served as plain-text attachments, so stored HTML never runs in a browser."""
    source = await session.get(ResearchSource, source_id)
    if source is None or source.brand_id != brand_id:
        raise not_found("source")
    key = source.text_storage_key if form == "text" else source.snapshot_storage_key
    if source.kind != "web_page" or key is None:
        raise ProblemError(409, "no_snapshot", "only captured web pages have a snapshot")
    name = f"page-{source.content_hash or source.id}"[:80]
    suffix = ".txt" if form == "text" else f".{key.rsplit('.', 1)[-1]}.txt"
    return await store.presign_download(
        key, name + suffix, "text/plain; charset=utf-8", ttl_seconds
    )
