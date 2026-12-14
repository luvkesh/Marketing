"""Research sources, findings and web page captures (backlog 3.1.1 to 3.1.3; PRD RES-01).
Reading needs ``knowledge.read``; recording and asking for a capture need
``knowledge.write``."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.research import capture as captures
from mos.research import service as svc
from mos.research.models import ResearchCapture, ResearchFinding, ResearchSource
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/research", tags=["research"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Grade = Literal["A", "B", "C", "D"]


class ResearchReferenceIn(BaseModel):
    """Something a person read: a report, an article, a published statistic."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["reference"]
    title: str = Field(min_length=1, max_length=300)
    url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://\S+$")
    publisher: str | None = Field(default=None, min_length=1, max_length=200)
    retrieved_at: AwareDatetime = Field(description="When the person read it.")
    excerpt: str | None = Field(default=None, max_length=4000)


class ResearchDocumentIn(BaseModel):
    """A verified document in the brand's knowledge base."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["knowledge_document"]
    document_id: UUID
    excerpt: str | None = Field(default=None, max_length=4000)


class ResearchMetricIn(BaseModel):
    """A stored KPI calculation of the brand (``POST …/measurement/calculations``)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["metric_calculation"]
    calculation_id: UUID
    excerpt: str | None = Field(default=None, max_length=4000)


ResearchSourceIn = Annotated[
    ResearchReferenceIn | ResearchDocumentIn | ResearchMetricIn, Field(discriminator="kind")
]


class ResearchSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    title: str
    url: str | None
    publisher: str | None
    retrieved_at: datetime
    content_hash: str | None
    excerpt: str | None
    knowledge_document_id: UUID | None
    metric_calculation_id: UUID | None
    data_realm: str
    created_at: datetime
    max_grade: Grade = Field(description="The strongest evidence grade this source supports.")
    has_snapshot: bool = Field(
        description="A captured web page: its text and bytes can be downloaded (…/snapshot)."
    )


class ResearchCitationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: UUID
    locator: str | None = Field(default=None, max_length=200, description="Page or section.")
    quote: str | None = Field(default=None, max_length=2000)


class ResearchFindingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=5000)
    relevance: Decimal = Field(ge=0, le=1, max_digits=3, decimal_places=2)
    evidence_grade: Grade
    sources: list[ResearchCitationIn] = Field(
        description="At least one; a finding without a source is refused."
    )


class ResearchCitationOut(BaseModel):
    source: ResearchSourceOut
    locator: str | None
    quote: str | None


class ResearchFindingOut(BaseModel):
    id: UUID
    topic: str
    summary: str
    relevance: Decimal
    evidence_grade: Grade
    status: Literal["active", "archived"]
    data_realm: str
    created_by_type: str
    created_at: datetime
    archived_at: datetime | None
    archive_reason: str | None
    sources: list[ResearchCitationOut]


class ResearchArchiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)


def _source_out(source: ResearchSource) -> ResearchSourceOut:
    return ResearchSourceOut(
        id=source.id,
        kind=source.kind,
        title=source.title,
        url=source.url,
        publisher=source.publisher,
        retrieved_at=source.retrieved_at,
        content_hash=source.content_hash,
        excerpt=source.excerpt,
        knowledge_document_id=source.knowledge_document_id,
        metric_calculation_id=source.metric_calculation_id,
        data_realm=source.data_realm,
        created_at=source.created_at,
        max_grade=source.max_grade,
        has_snapshot=source.snapshot_storage_key is not None,
    )


def _finding_out(finding: ResearchFinding, cited: list[svc.Cited]) -> ResearchFindingOut:
    return ResearchFindingOut(
        id=finding.id,
        topic=finding.topic,
        summary=finding.summary,
        relevance=finding.relevance,
        evidence_grade=finding.evidence_grade,
        status=finding.status,
        data_realm=finding.data_realm,
        created_by_type=finding.created_by_type,
        created_at=finding.created_at,
        archived_at=finding.archived_at,
        archive_reason=finding.archive_reason,
        sources=[
            ResearchCitationOut(
                source=_source_out(c.source), locator=c.link.locator, quote=c.link.quote
            )
            for c in cited
        ],
    )


@router.get("/sources", response_model=list[ResearchSourceOut])
async def list_sources(
    s: Read,
    maker: Maker,
    kind: Literal["reference", "knowledge_document", "metric_calculation", "web_page"]
    | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ResearchSourceOut]:
    query = select(ResearchSource).where(ResearchSource.brand_id == s.brand_id)
    if kind is not None:
        query = query.where(ResearchSource.kind == kind)
    async with tenant_session(s.ctx, maker) as session:
        rows = await session.scalars(
            query.order_by(ResearchSource.created_at.desc(), ResearchSource.id.desc()).limit(limit)
        )
        return [_source_out(r) for r in rows]


@router.post("/sources", response_model=ResearchSourceOut, status_code=201)
async def add_source(body: ResearchSourceIn, s: Write, maker: Maker) -> ResearchSourceOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        if isinstance(body, ResearchReferenceIn):
            source = await svc.add_reference(
                session,
                s.ctx,
                s.brand_id,
                title=body.title,
                url=body.url,
                publisher=body.publisher,
                retrieved_at=body.retrieved_at,
                excerpt=body.excerpt,
                now=datetime.now(UTC),
            )
        elif isinstance(body, ResearchDocumentIn):
            source = await svc.add_document(
                session, s.ctx, s.brand_id, document_id=body.document_id, excerpt=body.excerpt
            )
        else:
            source = await svc.add_metric(
                session, s.ctx, s.brand_id, calculation_id=body.calculation_id, excerpt=body.excerpt
            )
        return _source_out(source)


@router.get("/findings", response_model=list[ResearchFindingOut])
async def list_findings(
    s: Read,
    maker: Maker,
    status: Literal["active", "archived", "all"] = "active",
    topic: Annotated[str | None, Query(max_length=200)] = None,
    realm: Literal["live", "demo", "test"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ResearchFindingOut]:
    query = select(ResearchFinding).where(ResearchFinding.brand_id == s.brand_id)
    if status != "all":
        query = query.where(ResearchFinding.status == status)
    if topic is not None:
        query = query.where(ResearchFinding.topic == topic)
    if realm is not None:
        query = query.where(ResearchFinding.data_realm == realm)
    async with tenant_session(s.ctx, maker) as session:
        findings = list(
            await session.scalars(
                query.order_by(ResearchFinding.created_at.desc(), ResearchFinding.id.desc()).limit(
                    limit
                )
            )
        )
        cited = await svc.citations(session, [f.id for f in findings])
        return [_finding_out(f, cited[f.id]) for f in findings]


@router.post("/findings", response_model=ResearchFindingOut, status_code=201)
async def create_finding(body: ResearchFindingIn, s: Write, maker: Maker) -> ResearchFindingOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        finding, cited = await svc.create_finding(
            session,
            s.ctx,
            s.brand_id,
            topic=body.topic,
            summary=body.summary,
            relevance=body.relevance,
            evidence_grade=body.evidence_grade,
            citations=[svc.Citation(c.source_id, c.locator, c.quote) for c in body.sources],
        )
        await session.refresh(finding)
        return _finding_out(finding, cited)


@router.get("/findings/{finding_id}", response_model=ResearchFindingOut)
async def get_finding(finding_id: UUID, s: Read, maker: Maker) -> ResearchFindingOut:
    async with tenant_session(s.ctx, maker) as session:
        finding = await session.get(ResearchFinding, finding_id)
        if finding is None or finding.brand_id != s.brand_id:
            raise not_found("finding")
        cited = await svc.citations(session, [finding.id])
        return _finding_out(finding, cited[finding.id])


@router.post("/findings/{finding_id}/archive", response_model=ResearchFindingOut)
async def archive_finding(
    finding_id: UUID, body: ResearchArchiveIn, s: Write, maker: Maker
) -> ResearchFindingOut:
    async with tenant_session(s.ctx, maker) as session:
        finding = await svc.archive_finding(
            session, s.ctx, s.brand_id, finding_id, reason=body.reason, now=datetime.now(UTC)
        )
        await session.refresh(finding)
        cited = await svc.citations(session, [finding.id])
        return _finding_out(finding, cited[finding.id])


class ResearchCaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2000, description="A public http(s) page.")


class ResearchCaptureOut(BaseModel):
    """A request to read a web page into research. ``reason`` says why it was refused
    (robots_txt, private_address, too_large, unsupported_type, http_status, no_text, ...)
    or failed (unreachable, timeout, dns, robots_unreachable, capture_error)."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    url: str
    status: Literal["requested", "captured", "refused", "failed"]
    reason: str | None
    detail: str | None
    source_id: UUID | None
    created_at: datetime
    finished_at: datetime | None


class SnapshotOut(BaseModel):
    url: str


@router.post("/captures", response_model=ResearchCaptureOut, status_code=202)
async def request_capture(body: ResearchCaptureIn, s: Write, maker: Maker) -> ResearchCapture:
    """Queues the page; the worker reads it once. Poll the capture until it leaves
    ``requested``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        capture = await captures.request(session, s.ctx, s.brand_id, body.url)
        await session.refresh(capture)
        return capture


@router.get("/captures", response_model=list[ResearchCaptureOut])
async def list_captures(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ResearchCapture]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await session.scalars(
            select(ResearchCapture)
            .where(ResearchCapture.brand_id == s.brand_id)
            .order_by(ResearchCapture.created_at.desc(), ResearchCapture.id.desc())
            .limit(limit)
        )
        return list(rows)


@router.get("/captures/{capture_id}", response_model=ResearchCaptureOut)
async def get_capture(capture_id: UUID, s: Read, maker: Maker) -> ResearchCapture:
    async with tenant_session(s.ctx, maker) as session:
        capture = await session.get(ResearchCapture, capture_id)
        if capture is None or capture.brand_id != s.brand_id:
            raise not_found("capture")
        return capture


@router.get("/sources/{source_id}/snapshot", response_model=SnapshotOut)
async def download_snapshot(
    source_id: UUID,
    s: Read,
    maker: Maker,
    store: Store,
    response: Response,
    form: Literal["text", "original"] = "text",
) -> SnapshotOut:
    """A five-minute link to a captured page as it was read: its text, or the bytes as
    fetched (as a plain-text attachment)."""
    response.headers["Cache-Control"] = "no-store"
    async with tenant_session(s.ctx, maker) as session:
        url = await captures.snapshot_url(session, store, s.brand_id, source_id, form, 300)
    return SnapshotOut(url=url)
