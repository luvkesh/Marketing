"""Research sources, findings, web page captures and questions for the research agent
(backlog 3.1.1 to 3.1.5; PRD RES-01), and reads of the brand's own website (3.2.1). Reading
needs ``knowledge.read``; recording, asking for a capture, asking the agent and deciding on
its proposals need ``knowledge.write``; reading the brand's site needs ``brand.site_read``
(owners only), with the owner confirming the domain."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.research import business_drafts, profile_drafts, questions
from mos.research import capture as captures
from mos.research import service as svc
from mos.research import site as sites
from mos.research.models import (
    ResearchCapture,
    ResearchFinding,
    ResearchProfileDraft,
    ResearchQuestion,
    ResearchSiteRead,
    ResearchSource,
)
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/research", tags=["research"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
SiteOwner = Annotated[BrandScope, Depends(brand_scope("brand.site_read"))]
Guidelines = Annotated[BrandScope, Depends(brand_scope("guidelines.write"))]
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


class ResearchQueryReportIn(BaseModel):
    """A stored Search Console query report (``POST …/measurement/search-query-reports``)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["search_query_report"]
    report_id: UUID
    excerpt: str | None = Field(default=None, max_length=4000)


ResearchSourceIn = Annotated[
    ResearchReferenceIn | ResearchDocumentIn | ResearchMetricIn | ResearchQueryReportIn,
    Field(discriminator="kind"),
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
    search_query_report_id: UUID | None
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
    created_by_id: UUID | None = Field(
        default=None, description="The person who recorded it, when a person did."
    )
    proposed_by_execution_id: UUID | None = Field(
        description="The research agent's run that proposed it, when a person accepted it."
    )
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
        search_query_report_id=source.search_query_report_id,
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
        created_by_id=finding.created_by_id if finding.created_by_type == "user" else None,
        proposed_by_execution_id=finding.proposed_by_execution_id,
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
    kind: Literal[
        "reference", "knowledge_document", "metric_calculation", "web_page", "search_query_report"
    ]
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
        elif isinstance(body, ResearchMetricIn):
            source = await svc.add_metric(
                session, s.ctx, s.brand_id, calculation_id=body.calculation_id, excerpt=body.excerpt
            )
        else:
            source = await svc.add_query_report(
                session, s.ctx, s.brand_id, report_id=body.report_id, excerpt=body.excerpt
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


# --- reading the brand's own website (backlog 3.2.1) ---------------------------------------


class ResearchSiteReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(
        min_length=3,
        max_length=300,
        description="The brand's website, as a domain or its address (example.com).",
    )
    confirm: bool = Field(
        description="The owner confirms the domain is the brand's own site and may be read."
    )
    max_pages: int = Field(default=sites.MAX_PAGES, ge=1, le=sites.MAX_PAGES)


class ResearchSitePagesOut(BaseModel):
    """How many of the read's pages are waiting, captured, refused or failed."""

    requested: int = 0
    captured: int = 0
    refused: int = 0
    failed: int = 0


class ResearchSiteReadOut(BaseModel):
    """A read of the brand's own website. ``reason`` says why it failed (unknown_host,
    private_address, robots_unreachable, unreachable, timeout, dns, ...)."""

    id: UUID
    domain: str
    max_pages: int
    status: Literal["requested", "reading", "read", "failed"]
    reason: str | None
    detail: str | None
    sitemaps: list[str]
    pages_listed: int | None
    pages: ResearchSitePagesOut
    requested_by: UUID
    created_at: datetime
    finished_at: datetime | None


class ResearchSiteReadDetailOut(ResearchSiteReadOut):
    captures: list[ResearchCaptureOut] = Field(description="Its pages, in reading order.")


def _site_read_out(row: ResearchSiteRead, counts: dict[str, int]) -> dict[str, Any]:
    return {
        "id": row.id,
        "domain": row.domain,
        "max_pages": row.max_pages,
        "status": row.status,
        "reason": row.reason,
        "detail": row.detail,
        "sitemaps": list(row.sitemaps),
        "pages_listed": row.pages_listed,
        "pages": ResearchSitePagesOut(**counts),
        "requested_by": row.requested_by,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }


@router.post("/site-reads", response_model=ResearchSiteReadOut, status_code=202)
async def request_site_read(
    body: ResearchSiteReadIn, s: SiteOwner, maker: Maker
) -> ResearchSiteReadOut:
    """Queues a read of the brand's own website: robots.txt, the sitemaps, then at most
    ``max_pages`` pages, one at a time, each a web page source. Owners only."""
    if not body.confirm:
        raise ProblemError(
            422, "confirmation_required", "confirm that this is the brand's own website"
        )
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await sites.request(session, s.ctx, s.brand_id, body.domain, max_pages=body.max_pages)
        await session.refresh(row)
        return ResearchSiteReadOut(**_site_read_out(row, {}))


@router.get("/site-reads", response_model=list[ResearchSiteReadOut])
async def list_site_reads(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[ResearchSiteReadOut]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await sites.reads(session, s.brand_id, limit)
        counts = await sites.page_counts(session, [r.id for r in rows])
        return [ResearchSiteReadOut(**_site_read_out(r, counts.get(r.id, {}))) for r in rows]


@router.get("/site-reads/{site_read_id}", response_model=ResearchSiteReadDetailOut)
async def get_site_read(site_read_id: UUID, s: Read, maker: Maker) -> ResearchSiteReadDetailOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await sites.get(session, s.brand_id, site_read_id)
        counts = await sites.page_counts(session, [row.id])
        pages = await sites.pages(session, row.id)
        return ResearchSiteReadDetailOut(
            **_site_read_out(row, counts.get(row.id, {})),
            captures=[ResearchCaptureOut.model_validate(c) for c in pages],
        )


# --- guideline proposals from the site (backlog 3.2.1) -----------------------------------


class ResearchProfileDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_read_id: UUID = Field(description="A finished read of the brand's own website.")


class ResearchProfileCitationOut(BaseModel):
    source_id: UUID
    quote: str
    title: str | None
    url: str | None


class ResearchProfileProposalOut(BaseModel):
    """One proposed guideline section; it waits on the Guidelines page as ``guideline_id``
    until a person confirms or rejects it."""

    section: str
    text: str
    rationale: str
    citations: list[ResearchProfileCitationOut]
    warnings: list[str] = Field(description="What a person should check before accepting it.")
    guideline_id: UUID


class ResearchProfileDraftOut(BaseModel):
    """A request for guideline proposals from a site read, and the brand profiler's answer.
    ``reason`` says why it failed (no active agent version, no usable answer...)."""

    id: UUID
    site_read_id: UUID
    status: Literal["requested", "drafting", "proposed", "failed"]
    reason: str | None
    summary: str | None
    gaps: list[str]
    confidence: Literal["low", "medium", "high"] | None
    proposals: list[ResearchProfileProposalOut]
    requested_by: UUID
    created_at: datetime
    finished_at: datetime | None


def _profile_draft_out(row: ResearchProfileDraft) -> ResearchProfileDraftOut:
    return ResearchProfileDraftOut.model_validate(
        {
            "id": row.id,
            "site_read_id": row.site_read_id,
            "status": row.status,
            "reason": row.reason,
            "summary": row.summary,
            "gaps": list(row.gaps),
            "confidence": row.confidence,
            "proposals": list(row.proposals),
            "requested_by": row.requested_by,
            "created_at": row.created_at,
            "finished_at": row.finished_at,
        }
    )


@router.post("/profile-drafts", response_model=ResearchProfileDraftOut, status_code=202)
async def request_profile_draft(
    body: ResearchProfileDraftIn, s: Guidelines, maker: Maker
) -> ResearchProfileDraftOut:
    """Asks the brand profiler for guideline proposals from a finished site read. Its
    proposals wait on the Guidelines page; none is confirmed without a person."""
    async with tenant_session(s.ctx, maker) as session:
        row = await profile_drafts.ask(session, s.ctx, s.brand_id, body.site_read_id)
        await session.refresh(row)
        return _profile_draft_out(row)


@router.get("/profile-drafts", response_model=list[ResearchProfileDraftOut])
async def list_profile_drafts(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[ResearchProfileDraftOut]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await profile_drafts.listed(session, s.brand_id, limit=limit)
        return [_profile_draft_out(r) for r in rows]


@router.get("/profile-drafts/{draft_id}", response_model=ResearchProfileDraftOut)
async def get_profile_draft(draft_id: UUID, s: Read, maker: Maker) -> ResearchProfileDraftOut:
    async with tenant_session(s.ctx, maker) as session:
        return _profile_draft_out(await profile_drafts.get(session, s.brand_id, draft_id))


# --- setup answers from the business profiler -------------------------------------------


class BusinessCitationOut(BaseModel):
    source_id: UUID
    quote: str
    title: str | None
    url: str | None


class BusinessCompetitorOut(BaseModel):
    name: str
    domain: str | None
    why: str


class BusinessAnswersOut(BaseModel):
    """The business profiler's setup answers, for setup to show filled in. Competitors are
    ideas from what the agent knows of the market, not from the pages."""

    summary: str
    business_category: str | None
    industry: str | None
    products_and_services_summary: str | None
    business_models: list[str]
    countries: list[str]
    languages: list[str]
    sales_channels: list[str]
    unique_selling_propositions: list[str]
    goals: list[str]
    competitors: list[BusinessCompetitorOut]
    citations: list[BusinessCitationOut]
    gaps: list[str]
    confidence: Literal["low", "medium", "high"]
    warnings: list[str] = Field(description="What a person should check before saving them.")


class BusinessDraftOut(BaseModel):
    """A run of the business profiler after setup's read of the site. ``reason`` says why it
    failed; setup then keeps the answers code read."""

    id: UUID
    site_read_id: UUID
    status: Literal["requested", "drafting", "proposed", "failed"]
    reason: str | None
    answers: BusinessAnswersOut | None
    created_at: datetime
    finished_at: datetime | None


@router.get("/business-drafts/latest", response_model=BusinessDraftOut | None)
async def latest_business_draft(s: Read, maker: Maker) -> BusinessDraftOut | None:
    """The newest setup answers the AI team wrote for this brand, or null."""
    async with tenant_session(s.ctx, maker) as session:
        row = await business_drafts.latest(session, s.brand_id)
        if row is None:
            return None
        return BusinessDraftOut.model_validate(
            {
                "id": row.id,
                "site_read_id": row.site_read_id,
                "status": row.status,
                "reason": row.reason,
                "answers": row.proposal,
                "created_at": row.created_at,
                "finished_at": row.finished_at,
            }
        )


# --- questions for the research agent (backlog 3.1.5) --------------------------------------


class ResearchQuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=500)
    source_ids: list[UUID] | None = Field(
        default=None,
        max_length=questions.MAX_SOURCES,
        description="The sources the agent may read; the brand's 30 most recent when left out.",
    )
    agent: Literal["d2.market_researcher", "d2.keyword_analyst"] = Field(
        default="d2.market_researcher",
        description="The keyword analyst takes exactly one source: a cited query report.",
    )


class ResearchProposalCitationOut(BaseModel):
    source_id: UUID
    locator: str | None
    quote: str | None


class ResearchProposalOut(BaseModel):
    """One finding the agent proposed. It becomes a finding only when a person accepts it."""

    index: int
    topic: str
    summary: str
    evidence_grade: Grade
    relevance: int = Field(description="0 to 100, as the agent rated it for the question.")
    citations: list[ResearchProposalCitationOut]
    intent: str | None = Field(
        default=None, description="A keyword cluster's search intent (keyword analyst)."
    )
    queries: list[str] = Field(
        default_factory=list, description="A keyword cluster's queries (keyword analyst)."
    )
    issues: list[str]
    status: Literal["pending", "accepted", "rejected"]
    finding_id: UUID | None
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None


class ResearchQuestionOut(BaseModel):
    """``reason`` says why a question failed (for example: the research agent has no active
    version yet)."""

    id: UUID
    question: str
    agent_key: Literal["d2.market_researcher", "d2.keyword_analyst"]
    status: Literal["requested", "researching", "answered", "failed"]
    reason: str | None
    source_ids: list[UUID]
    summary: str | None
    gaps: list[str]
    confidence: Literal["low", "medium", "high"] | None
    proposals: list[ResearchProposalOut]
    agent_execution_id: UUID | None
    requested_by: UUID
    data_realm: str
    created_at: datetime
    finished_at: datetime | None


class ResearchProposalRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=500)


def _proposal_out(index: int, p: dict[str, Any]) -> ResearchProposalOut:
    return ResearchProposalOut(
        index=index,
        topic=p["topic"],
        summary=p["summary"],
        evidence_grade=p["evidence_grade"],
        relevance=p["relevance"],
        citations=[
            ResearchProposalCitationOut(
                source_id=c["source_id"], locator=c.get("locator"), quote=c.get("quote")
            )
            for c in p["citations"]
        ],
        intent=p.get("intent"),
        queries=p.get("queries", []),
        issues=p.get("issues", []),
        status=p["status"],
        finding_id=p.get("finding_id"),
        decided_by=p.get("decided_by"),
        decided_at=p.get("decided_at"),
        note=p.get("note"),
    )


def _question_out(row: ResearchQuestion) -> ResearchQuestionOut:
    return ResearchQuestionOut(
        id=row.id,
        question=row.question,
        agent_key=row.agent_key,
        status=row.status,
        reason=row.reason,
        source_ids=row.source_ids,
        summary=row.summary,
        gaps=row.gaps,
        confidence=row.confidence,
        proposals=[_proposal_out(i, p) for i, p in enumerate(row.proposals)],
        agent_execution_id=row.agent_execution_id,
        requested_by=row.requested_by,
        data_realm=row.data_realm,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


@router.post("/questions", response_model=ResearchQuestionOut, status_code=202)
async def ask_question(body: ResearchQuestionIn, s: Write, maker: Maker) -> ResearchQuestionOut:
    """Queues the question for the research agent. Poll it until it leaves ``requested``
    and ``researching``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        row = await questions.ask(
            session,
            s.ctx,
            s.brand_id,
            question=body.question,
            source_ids=body.source_ids,
            agent=body.agent,
        )
        await session.refresh(row)
        return _question_out(row)


@router.get("/questions", response_model=list[ResearchQuestionOut])
async def list_questions(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ResearchQuestionOut]:
    async with tenant_session(s.ctx, maker) as session:
        return [_question_out(r) for r in await questions.listed(session, s.brand_id, limit=limit)]


@router.get("/questions/{question_id}", response_model=ResearchQuestionOut)
async def get_question(question_id: UUID, s: Read, maker: Maker) -> ResearchQuestionOut:
    async with tenant_session(s.ctx, maker) as session:
        return _question_out(await questions.get(session, s.brand_id, question_id))


@router.post(
    "/questions/{question_id}/proposals/{index}/accept", response_model=ResearchQuestionOut
)
async def accept_proposal(
    question_id: UUID, index: int, s: Write, maker: Maker
) -> ResearchQuestionOut:
    """Records the proposal as a finding in your name; the finding names the agent's run."""
    async with tenant_session(s.ctx, maker) as session:
        row, _ = await questions.accept(
            session, s.ctx, s.brand_id, question_id, index, datetime.now(UTC)
        )
        await session.refresh(row)
        return _question_out(row)


@router.post(
    "/questions/{question_id}/proposals/{index}/reject", response_model=ResearchQuestionOut
)
async def reject_proposal(
    question_id: UUID, index: int, body: ResearchProposalRejectIn, s: Write, maker: Maker
) -> ResearchQuestionOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await questions.reject(
            session, s.ctx, s.brand_id, question_id, index, body.note, datetime.now(UTC)
        )
        await session.refresh(row)
        return _question_out(row)
