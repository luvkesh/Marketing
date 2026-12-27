"""Knowledge base: verified facts, secure upload, ingest and search (backlog E1.5)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.malware import Scanner
from mos.knowledge import documents as docs
from mos.knowledge import facts
from mos.knowledge import search as kb_search
from mos.knowledge.embeddings import Embedder

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["knowledge"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Confirm = Annotated[BrandScope, Depends(brand_scope("facts.confirm"))]


def get_scanner(request: Request) -> Scanner:
    scanner: Scanner = request.app.state.scanner
    return scanner


def get_limits(request: Request) -> docs.UploadLimits:
    settings: Settings = request.app.state.settings
    return docs.UploadLimits(settings.upload_max_bytes, settings.upload_url_ttl_seconds)


def get_embedder(request: Request) -> Embedder:
    embedder: Embedder = request.app.state.embedder
    return embedder


EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
AvScanner = Annotated[Scanner, Depends(get_scanner)]
Limits = Annotated[docs.UploadLimits, Depends(get_limits)]


# --- verified business facts -------------------------------------------------------------


class FactIn(BaseModel):
    value: JsonValue
    source_ref: str | None = Field(default=None, max_length=500)

    @field_validator("value")
    @classmethod
    def _not_null(cls, value: JsonValue) -> JsonValue:
        if value is None:
            raise ValueError("a fact needs a value; retract it instead of setting null")
        return value


class ProposalIn(FactIn):
    rationale: str = Field(min_length=3, max_length=2000)


class DecisionIn(BaseModel):
    accept: bool


class FactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    key: str
    version: int
    status: str
    is_current: bool
    value: Any
    source_ref: str | None
    rationale: str | None
    created_by_type: str
    created_at: datetime
    confirmed_by: UUID | None
    confirmed_at: datetime | None


class FactsOverview(BaseModel):
    confirmed: list[FactOut]
    proposals: list[FactOut]


@router.get("/facts", response_model=FactsOverview)
async def list_facts(s: Read, maker: Maker) -> FactsOverview:
    async with tenant_session(s.ctx, maker) as session:
        confirmed, pending = await facts.overview(session, s.brand_id)
        return FactsOverview(
            confirmed=[FactOut.model_validate(f) for f in confirmed],
            proposals=[FactOut.model_validate(f) for f in pending],
        )


@router.put("/facts/{key}", response_model=FactOut)
async def confirm_fact(key: str, body: FactIn, s: Confirm, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await facts.confirm(session, s.ctx, s.brand_id, key, body.value, body.source_ref)


@router.delete("/facts/{key}", response_model=FactOut)
async def retract_fact(key: str, s: Confirm, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await facts.retract(session, s.ctx, s.brand_id, key)


@router.get("/facts/{key}/history", response_model=list[FactOut])
async def fact_history(key: str, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await facts.history(session, s.brand_id, key)


@router.post("/facts/{key}/proposals", response_model=FactOut, status_code=201)
async def propose_fact(key: str, body: ProposalIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await facts.propose(
            session,
            s.ctx,
            s.brand_id,
            key,
            body.value,
            source_ref=body.source_ref,
            rationale=body.rationale,
        )


@router.post("/facts/proposals/{proposal_id}/decision", response_model=FactOut)
async def decide_fact(proposal_id: UUID, body: DecisionIn, s: Confirm, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await facts.decide(session, s.ctx, s.brand_id, proposal_id, accept=body.accept)


# --- documents ---------------------------------------------------------------------------


class UploadIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(max_length=100)
    size_bytes: int = Field(gt=0)
    # "own": the company wrote it; "outside": anyone else (a competitor's brochure, a
    # customer's PDF). Outside files reach the AI team as untrusted content. Unsaid is outside.
    source: docs.DocumentSource = "outside"


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    filename: str
    declared_type: str
    detected_type: str | None
    size_bytes: int
    sha256: str | None
    trust: str
    status: str
    status_reason: str | None
    scan_status: str
    scan_engine: str | None
    scan_signature: str | None
    chunk_count: int | None
    text_truncated: bool
    embedding_model: str | None
    created_at: datetime


class UploadTicket(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class UploadStarted(BaseModel):
    document: DocumentOut
    upload: UploadTicket


class DownloadOut(BaseModel):
    url: str


@router.get("/knowledge/documents", response_model=list[DocumentOut])
async def list_documents(s: Read, maker: Maker, limits: Limits) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await docs.list_documents(session, s.brand_id, limits)


@router.post("/knowledge/documents", response_model=UploadStarted, status_code=201)
async def start_upload(
    body: UploadIn, s: Write, maker: Maker, store: Store, limits: Limits
) -> UploadStarted:
    async with tenant_session(s.ctx, maker) as session:
        doc, upload = await docs.start_upload(
            session,
            s.ctx,
            store,
            limits,
            s.brand_id,
            title=body.title,
            filename=body.filename,
            content_type=body.content_type,
            size_bytes=body.size_bytes,
            source=body.source,
        )
        out = DocumentOut.model_validate(doc)
    return UploadStarted(
        document=out,
        upload=UploadTicket(url=upload.url, fields=upload.fields, expires_at=upload.expires_at),
    )


@router.post(
    "/knowledge/documents/{document_id}/complete", response_model=DocumentOut, status_code=202
)
async def complete_upload(
    document_id: UUID,
    s: Write,
    maker: Maker,
    store: Store,
    scanner: AvScanner,
    embedder: EmbedderDep,
    limits: Limits,
    background: BackgroundTasks,
) -> Any:
    """Checks run after the response; poll the document until it leaves ``verifying``."""
    async with tenant_session(s.ctx, maker) as session:
        doc = await docs.complete_upload(session, s.ctx, store, s.brand_id, document_id)
        out = DocumentOut.model_validate(doc)
    deps = docs.IngestDeps(store=store, scanner=scanner, embedder=embedder, limits=limits)
    background.add_task(docs.ingest, maker, s.ctx, deps, s.brand_id, document_id)
    return out


@router.post("/knowledge/documents/{document_id}/cancel", response_model=DocumentOut)
async def cancel_upload(document_id: UUID, s: Write, maker: Maker, store: Store) -> Any:
    """The file never reached storage: the document ends as cancelled and leaves the list."""
    async with tenant_session(s.ctx, maker) as session:
        return DocumentOut.model_validate(
            await docs.cancel_upload(session, s.ctx, store, s.brand_id, document_id)
        )


@router.get("/knowledge/documents/{document_id}", response_model=DocumentOut)
async def get_document(document_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await docs.get_document(session, s.brand_id, document_id)


@router.get("/knowledge/documents/{document_id}/download", response_model=DownloadOut)
async def download_document(
    document_id: UUID, s: Read, maker: Maker, store: Store, response: Response
) -> DownloadOut:
    response.headers["Cache-Control"] = "no-store"
    async with tenant_session(s.ctx, maker) as session:
        url = await docs.download_url(session, store, s.brand_id, document_id, 300)
    return DownloadOut(url=url)


class SearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    trust: str
    ordinal: int
    page_start: int | None
    page_end: int | None
    text: str
    score: float
    matched: list[str]
    similarity: float | None


class SearchOut(BaseModel):
    query: str
    mode: str
    embedding_model: str
    results: list[SearchHit]


@router.get("/knowledge/search", response_model=SearchOut)
async def search_knowledge(
    s: Read,
    maker: Maker,
    embedder: EmbedderDep,
    q: Annotated[str, Query(min_length=2, max_length=500)],
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid",
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SearchOut:
    async with tenant_session(s.ctx, maker) as session:
        hits = await kb_search.search(session, s.brand_id, embedder, q, mode=mode, limit=limit)
    return SearchOut(
        query=q,
        mode=mode,
        embedding_model=embedder.model,
        results=[SearchHit.model_validate(h, from_attributes=True) for h in hits],
    )
