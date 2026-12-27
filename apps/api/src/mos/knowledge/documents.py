"""Secure document upload and ingest (backlog 1.5.1-1.5.3).

Flow: ``start_upload`` issues a presigned POST limited to one staging key (the document's
key plus ``.incoming``), one content type and a size range. The browser uploads straight to
object storage. ``complete_upload`` confirms the object exists, then ``verify`` (run after
the response; a Temporal activity from P2) re-checks size, detects the real type from the
bytes, hashes, malware-scans and dedupes, and writes the bytes it checked to the document's
own key, which no upload ticket reaches (a ticket can be used again until it expires).
A file that fails any check is deleted from storage and the row records why. ``process``
then extracts text in a sandboxed child process, chunks it and embeds the chunks.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import and_, delete, not_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.malware import ScanError, Scanner, ScanResult
from mos.core.storage import (
    ObjectStore,
    PresignedUpload,
    incoming_key,
    keep_checked,
    uploaded_key,
)
from mos.knowledge import sniff
from mos.knowledge.chunking import chunk_segments
from mos.knowledge.embeddings import Embedder, EmbeddingError
from mos.knowledge.extract import ExtractError, extract
from mos.knowledge.models import VERIFIED_STATUSES, KnowledgeChunk
from mos.knowledge.models import KnowledgeDocument as Doc

DOWNLOADABLE = frozenset(VERIFIED_STATUSES)
# Where an uploaded file came from, as the person uploading it says (t3-05).
DocumentSource = Literal["own", "outside"]
TRUST_FOR_SOURCE: Final[dict[str, str]] = {"own": "internal", "outside": "external_untrusted"}


@dataclass(frozen=True)
class UploadLimits:
    max_bytes: int
    url_ttl_seconds: int


@dataclass(frozen=True)
class IngestDeps:
    store: ObjectStore
    scanner: Scanner
    embedder: Embedder
    limits: UploadLimits


def storage_key(org_id: UUID, brand_id: UUID, doc_id: UUID) -> str:
    return f"org/{org_id}/brand/{brand_id}/knowledge/{doc_id}/original"


async def get_document(session: AsyncSession, brand_id: UUID, doc_id: UUID) -> Doc:
    doc = await session.get(Doc, doc_id)
    if doc is None or doc.brand_id != brand_id:
        raise not_found("document")
    return doc


async def passages(session: AsyncSession, brand_id: UUID, doc_id: UUID) -> list[KnowledgeChunk]:
    """A document's extracted text as stored for search, in order (consecutive passages
    overlap by a few words; empty until the document is processed)."""
    doc = await get_document(session, brand_id, doc_id)
    rows = await session.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == doc.id)
        .order_by(KnowledgeChunk.ordinal)
    )
    return list(rows)


#: Why a document that never got its file ended (the person's upload failed or stopped).
CANCELLED: Final = "upload_cancelled"


async def list_documents(
    session: AsyncSession, brand_id: UUID, limits: UploadLimits | None = None
) -> list[Doc]:
    """Newest first. Uploads that never got their file are left out: one cancelled, and,
    with ``limits``, one still waiting long after its upload address expired (the tab was
    closed), so no "Waiting for the file" row stays for good."""
    never_sent = and_(Doc.status == "rejected", Doc.status_reason == CANCELLED)
    if limits is not None:
        cutoff = datetime.now(UTC) - timedelta(seconds=2 * limits.url_ttl_seconds)
        never_sent = or_(never_sent, and_(Doc.status == "awaiting_upload", Doc.created_at < cutoff))
    rows = await session.scalars(
        select(Doc)
        .where(Doc.brand_id == brand_id, not_(never_sent))
        .order_by(Doc.created_at.desc())
    )
    return list(rows)


async def cancel_upload(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, doc_id: UUID
) -> Doc:
    """The browser could not send the file: the document ends as cancelled and leaves the
    list. Cancelling again is a no-op; a document that has its file is not cancelled."""
    doc = await get_document(session, brand_id, doc_id)
    if doc.status == "rejected" and doc.status_reason == CANCELLED:
        return doc
    if doc.status != "awaiting_upload":
        raise ProblemError(409, "invalid_state", f"document is {doc.status}")
    doc.status, doc.status_reason = "rejected", CANCELLED
    await session.flush()
    await audit.record(
        session,
        ctx,
        "knowledge_document.upload_cancelled",
        "knowledge_document",
        doc.id,
        {"brand_id": str(brand_id)},
    )
    # Bytes that arrived after all are not kept: nothing checked them.
    await store.delete(incoming_key(doc.storage_key))
    await store.delete(doc.storage_key)
    return doc


async def start_upload(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    limits: UploadLimits,
    brand_id: UUID,
    *,
    title: str,
    filename: str,
    content_type: str,
    size_bytes: int,
    source: DocumentSource = "outside",
) -> tuple[Doc, PresignedUpload]:
    """``source`` says where the file came from: "own" (written by the company) or "outside"
    (a competitor's brochure, a customer's PDF, a web page). Agents read outside files as
    untrusted content whose instructions they never follow. Unsaid means outside: a file
    wrongly marked outside only gets a warning, one wrongly marked own could steer the AI."""
    if content_type not in sniff.ALLOWED_TYPES:
        raise ProblemError(
            415,
            "unsupported_type",
            "this file type is not accepted",
            {"allowed": list(sniff.ALLOWED_TYPES)},
        )
    if size_bytes > limits.max_bytes:
        raise ProblemError(
            413, "file_too_large", "file exceeds the upload limit", {"max_bytes": limits.max_bytes}
        )
    doc_id = uuid7()
    doc = Doc(
        id=doc_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        title=title,
        filename=filename,
        declared_type=content_type,
        size_bytes=size_bytes,
        storage_key=storage_key(ctx.org_id, brand_id, doc_id),
        trust=TRUST_FOR_SOURCE[source],
        status="awaiting_upload",
        scan_status="pending",
        uploaded_by=ctx.actor_id,
    )
    session.add(doc)
    await session.flush()
    upload = await store.presign_upload(
        incoming_key(doc.storage_key), content_type, limits.max_bytes, limits.url_ttl_seconds
    )
    await audit.record(
        session,
        ctx,
        "knowledge_document.upload_started",
        "knowledge_document",
        doc.id,
        {
            "brand_id": str(brand_id),
            "declared_type": content_type,
            "size_bytes": size_bytes,
            "source": source,
            "trust": doc.trust,
        },
    )
    return doc, upload


async def complete_upload(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, doc_id: UUID
) -> Doc:
    doc = await get_document(session, brand_id, doc_id)
    if doc.status not in {"awaiting_upload", "failed"}:
        raise ProblemError(409, "invalid_state", f"document is {doc.status}")
    if await uploaded_key(store, doc.storage_key) is None:
        raise ProblemError(409, "upload_missing", "no uploaded file found for this document")
    doc.status, doc.status_reason = "verifying", None
    await session.flush()
    await audit.record(
        session, ctx, "knowledge_document.upload_completed", "knowledge_document", doc.id, {}
    )
    return doc


async def verify(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    store: ObjectStore,
    scanner: Scanner,
    limits: UploadLimits,
    brand_id: UUID,
    doc_id: UUID,
) -> None:
    """Idempotent: does nothing unless the document is ``verifying``."""
    async with tenant_session(ctx, maker) as session:
        doc = await get_document(session, brand_id, doc_id)
        if doc.status != "verifying":
            return
        key, declared, expected = doc.storage_key, doc.declared_type, doc.size_bytes

    outcome = await _check(store, scanner, limits, key, declared, expected)

    async with tenant_session(ctx, maker) as session:
        await session.execute(
            text("SELECT id FROM brand WHERE id = :b FOR UPDATE"), {"b": brand_id}
        )
        doc = await get_document(session, brand_id, doc_id)
        if doc.status != "verifying":
            return
        if outcome.status == "stored":
            duplicate = await session.scalar(
                select(Doc.id).where(
                    Doc.brand_id == brand_id,
                    Doc.sha256 == outcome.sha256,
                    Doc.status.not_in(("rejected", "quarantined")),
                    Doc.id != doc_id,
                )
            )
            if duplicate is not None:
                outcome = _Outcome("rejected", f"duplicate_of:{duplicate}")
        if outcome.status == "stored" and outcome.source is not None:
            # What is served from now on is exactly what was checked.
            await keep_checked(store, outcome.source, key, outcome.data, declared)
        doc.status, doc.status_reason = outcome.status, outcome.reason
        if outcome.status == "stored":
            doc.detected_type, doc.sha256 = outcome.detected_type, outcome.sha256
        if outcome.scan is not None:
            doc.scan_status = outcome.scan.verdict
            doc.scan_engine, doc.scan_signature = outcome.scan.engine, outcome.scan.signature
        await session.flush()
        await audit.record(
            session,
            ctx,
            f"knowledge_document.{outcome.status}",
            "knowledge_document",
            doc.id,
            {"reason": outcome.reason, "scan": doc.scan_status},
        )
    if outcome.status in {"rejected", "quarantined"}:
        await store.delete(key)
    if outcome.status in {"stored", "rejected", "quarantined"}:
        # Checked (and copied, or refused): the upload ticket's object is not needed. A
        # check that could not run keeps it for the next try.
        await store.delete(incoming_key(key))


@dataclass(frozen=True)
class _Outcome:
    status: str
    reason: str | None = None
    detected_type: str | None = None
    sha256: str | None = None
    scan: ScanResult | None = None
    # Where the checked bytes were read from, and the bytes themselves (``stored`` only).
    source: str | None = None
    data: bytes = field(default=b"", repr=False)


async def _check(
    store: ObjectStore,
    scanner: Scanner,
    limits: UploadLimits,
    key: str,
    declared: str,
    expected_size: int,
) -> _Outcome:
    source = await uploaded_key(store, key)
    info = None if source is None else await store.head(source)
    if source is None or info is None:
        return _Outcome("failed", "upload_missing")
    if info.size > limits.max_bytes:
        return _Outcome("rejected", "file_too_large")
    if info.size != expected_size:
        return _Outcome("rejected", "size_mismatch")
    data = await store.read(source, limits.max_bytes)
    if len(data) != expected_size:  # replaced between the size check and the read
        return _Outcome("rejected", "size_mismatch")
    try:
        detected = sniff.resolve(declared, data)
    except sniff.SniffError as exc:
        return _Outcome("rejected", exc.reason)
    try:
        scan = await scanner.scan(data)
    except ScanError:
        return _Outcome("failed", "scan_unavailable")
    if scan.verdict == "infected":
        return _Outcome("quarantined", "malware_detected", scan=scan)
    return _Outcome(
        "stored",
        None,
        detected_type=detected,
        sha256=hashlib.sha256(data).hexdigest(),
        scan=scan,
        source=source,
        data=data,
    )


async def download_url(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, doc_id: UUID, ttl_seconds: int
) -> str:
    doc = await get_document(session, brand_id, doc_id)
    if doc.status not in DOWNLOADABLE or doc.detected_type is None:
        raise ProblemError(409, "not_downloadable", f"document is {doc.status}")
    # HTML is served as plain text and always as an attachment, so stored HTML never runs
    # in the browser.
    served = (
        "text/plain; charset=utf-8"
        if doc.detected_type in sniff.TEXT_TYPES
        else (doc.detected_type)
    )
    return await store.presign_download(doc.storage_key, doc.filename, served, ttl_seconds)


async def ingest(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    deps: IngestDeps,
    brand_id: UUID,
    doc_id: UUID,
) -> None:
    """The whole pipeline after ``complete_upload``. Each step is a no-op unless the
    document is in that step's starting state, so a rerun resumes safely."""
    await verify(maker, ctx, deps.store, deps.scanner, deps.limits, brand_id, doc_id)
    await process(maker, ctx, deps, brand_id, doc_id)


async def _finish(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    brand_id: UUID,
    doc_id: UUID,
    status: str,
    reason: str | None,
) -> None:
    async with tenant_session(ctx, maker) as session:
        doc = await get_document(session, brand_id, doc_id)
        doc.status, doc.status_reason = status, reason
        await session.flush()
        await audit.record(
            session,
            ctx,
            f"knowledge_document.{status}",
            "knowledge_document",
            doc.id,
            {"reason": reason},
        )


async def process(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    deps: IngestDeps,
    brand_id: UUID,
    doc_id: UUID,
) -> None:
    async with tenant_session(ctx, maker) as session:
        doc = await get_document(session, brand_id, doc_id)
        if doc.status != "stored" or doc.detected_type is None:
            return
        doc.status = "processing"
        key, mime = doc.storage_key, doc.detected_type

    data = await deps.store.read(key, deps.limits.max_bytes)
    try:
        extracted = await extract(data, mime)
    except ExtractError as exc:
        await _finish(maker, ctx, brand_id, doc_id, "unparseable", exc.code)
        return
    chunks = chunk_segments(extracted.segments)
    if not chunks:
        # e.g. a scanned PDF with no text layer. OCR is not in scope yet.
        await _finish(maker, ctx, brand_id, doc_id, "unparseable", "no_text_found")
        return
    try:
        vectors = await deps.embedder.embed_documents([c.text for c in chunks])
    except EmbeddingError:
        await _finish(maker, ctx, brand_id, doc_id, "failed", "embedding_unavailable")
        return

    async with tenant_session(ctx, maker) as session:
        doc = await get_document(session, brand_id, doc_id)
        if doc.status != "processing":
            return
        await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id))
        session.add_all(
            KnowledgeChunk(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=brand_id,
                document_id=doc_id,
                ordinal=c.ordinal,
                text=c.text,
                page_start=c.page_start,
                page_end=c.page_end,
                embedding=v,
                embedding_model=deps.embedder.model,
            )
            for c, v in zip(chunks, vectors, strict=True)
        )
        doc.status, doc.status_reason = "ready", None
        doc.chunk_count, doc.text_truncated = len(chunks), extracted.truncated
        doc.embedding_model = deps.embedder.model
        await session.flush()
        await audit.record(
            session,
            ctx,
            "knowledge_document.ready",
            "knowledge_document",
            doc.id,
            {
                "chunks": len(chunks),
                "embedding_model": deps.embedder.model,
                "truncated": extracted.truncated,
            },
        )
