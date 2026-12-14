"""Secure document upload (backlog 1.5.1).

Flow: ``start_upload`` issues a presigned POST limited to one key, one content type and a
size range. The browser uploads straight to object storage. ``complete_upload`` confirms
the object exists, then ``verify`` (run after the response; a Temporal activity from P2)
re-checks size, detects the real type from the bytes, hashes, malware-scans and dedupes.
A file that fails any check is deleted from storage and the row records why.
"""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.malware import ScanError, Scanner, ScanResult
from mos.core.storage import ObjectStore, PresignedUpload
from mos.knowledge import sniff
from mos.knowledge.models import KnowledgeDocument as Doc

DOWNLOADABLE = frozenset({"stored"})


@dataclass(frozen=True)
class UploadLimits:
    max_bytes: int
    url_ttl_seconds: int


def storage_key(org_id: UUID, brand_id: UUID, doc_id: UUID) -> str:
    return f"org/{org_id}/brand/{brand_id}/knowledge/{doc_id}/original"


async def get_document(session: AsyncSession, brand_id: UUID, doc_id: UUID) -> Doc:
    doc = await session.get(Doc, doc_id)
    if doc is None or doc.brand_id != brand_id:
        raise not_found("document")
    return doc


async def list_documents(session: AsyncSession, brand_id: UUID) -> list[Doc]:
    rows = await session.scalars(
        select(Doc).where(Doc.brand_id == brand_id).order_by(Doc.created_at.desc())
    )
    return list(rows)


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
) -> tuple[Doc, PresignedUpload]:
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
        trust="internal",
        status="awaiting_upload",
        scan_status="pending",
        uploaded_by=ctx.actor_id,
    )
    session.add(doc)
    await session.flush()
    upload = await store.presign_upload(
        doc.storage_key, content_type, limits.max_bytes, limits.url_ttl_seconds
    )
    await audit.record(
        session,
        ctx,
        "knowledge_document.upload_started",
        "knowledge_document",
        doc.id,
        {"brand_id": str(brand_id), "declared_type": content_type, "size_bytes": size_bytes},
    )
    return doc, upload


async def complete_upload(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, brand_id: UUID, doc_id: UUID
) -> Doc:
    doc = await get_document(session, brand_id, doc_id)
    if doc.status not in {"awaiting_upload", "failed"}:
        raise ProblemError(409, "invalid_state", f"document is {doc.status}")
    if await store.head(doc.storage_key) is None:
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


@dataclass(frozen=True)
class _Outcome:
    status: str
    reason: str | None = None
    detected_type: str | None = None
    sha256: str | None = None
    scan: ScanResult | None = None


async def _check(
    store: ObjectStore,
    scanner: Scanner,
    limits: UploadLimits,
    key: str,
    declared: str,
    expected_size: int,
) -> _Outcome:
    info = await store.head(key)
    if info is None:
        return _Outcome("failed", "upload_missing")
    if info.size > limits.max_bytes:
        return _Outcome("rejected", "file_too_large")
    if info.size != expected_size:
        return _Outcome("rejected", "size_mismatch")
    data = await store.read(key, limits.max_bytes)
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
        "stored", None, detected_type=detected, sha256=hashlib.sha256(data).hexdigest(), scan=scan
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
