"""Conversations beyond the brand's own accounts (backlog E6.8): the communities the brand
watches and their rules (6.8.1), and the threads found there (6.8.2). Reading needs
``brand.read``; adding a community, changing its rules, reading it now and dismissing a
thread need ``actions.execute``, the permission the brand's replies there need. A person
enters the rules; an agent never does."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.api.integration_routes import Tokens
from mos.api.measurement_routes import ObservationOut, SourceOut, SyncRunOut, source_out
from mos.community import discovery, drafts, external, sources
from mos.community.models import (
    DRAFT_STATUSES,
    EXTERNAL_MODES,
    EXTERNAL_STATUSES,
    INTENTS,
    MAX_DAILY_REPLIES,
    MAX_DRAFT,
    MAX_SOURCE_TERMS,
    SOURCE_PLATFORMS,
    SOURCE_STATUSES,
    THREAD_STATUSES,
    WRITERS,
)
from mos.core.config import get_settings
from mos.core.db import stepped_session, tenant_session
from mos.measurement.values import MetricValue
from mos.research.fetch import PageFetcher

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["conversations"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Analytics = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
SourcePlatform = Literal[SOURCE_PLATFORMS]  # type: ignore[valid-type]
SourceStatus = Literal[SOURCE_STATUSES]  # type: ignore[valid-type]
SourceRealm = Literal["live", "demo"]
Intent = Literal[INTENTS]  # type: ignore[valid-type]
ThreadStatus = Literal[THREAD_STATUSES]  # type: ignore[valid-type]
DraftStatus = Literal[DRAFT_STATUSES]  # type: ignore[valid-type]
Writer = Literal[WRITERS]  # type: ignore[valid-type]
ExternalMode = Literal[EXTERNAL_MODES]  # type: ignore[valid-type]
ExternalStatus = Literal[EXTERNAL_STATUSES]  # type: ignore[valid-type]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
Term = Annotated[str, Field(min_length=1, max_length=100)]


class CommunityRulesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    links_allowed: bool = Field(description="The community allows links in replies.")
    replies_welcome: bool = Field(description="The community welcomes replies from brands.")
    ai_replies_allowed: bool = Field(description="The community allows AI-written replies.")
    note: str | None = Field(None, max_length=2000, description="The rules as written there.")
    daily_reply_cap: int = Field(3, ge=1, le=MAX_DAILY_REPLIES)


class CommunitySourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    platform: SourcePlatform
    realm: SourceRealm = "live"
    place: str | None = Field(None, max_length=200)
    terms: list[Term] = Field(default_factory=list, max_length=MAX_SOURCE_TERMS)
    rules: CommunityRulesIn


class CommunitySourceChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[Term] | None = Field(None, max_length=MAX_SOURCE_TERMS)
    rules: CommunityRulesIn | None = None
    status: SourceStatus | None = None


class CommunitySourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    platform: SourcePlatform
    reader: str = Field(description="The read connector it is read with.")
    place: str | None
    terms: list[str]
    links_allowed: bool
    replies_welcome: bool
    ai_replies_allowed: bool
    rules_note: str | None
    daily_reply_cap: int
    rules_set_by: UUID
    rules_set_at: datetime
    status: SourceStatus
    data_realm: str
    created_by: UUID
    created_at: datetime


class CommunityPlaceOut(BaseModel):
    label: str
    pattern: str
    required: bool
    example: str


class CommunityPlatformOut(BaseModel):
    platform: SourcePlatform
    realm: SourceRealm
    available: bool
    name: str | None
    place: CommunityPlaceOut | None
    posting: Literal["api", "person"] | None = Field(
        description="api: replies go through the platform's API once approved; person: a "
        "person posts the draft and pastes the link."
    )
    ai_replies: bool | None = Field(description="False where AI-written answers are banned.")
    missing: str | None = Field(description="What the owner must supply first, if anything.")


def _rules(body: CommunityRulesIn) -> sources.Rules:
    return sources.Rules(
        links_allowed=body.links_allowed,
        replies_welcome=body.replies_welcome,
        ai_replies_allowed=body.ai_replies_allowed,
        note=body.note,
        daily_reply_cap=body.daily_reply_cap,
    )


@router.get("/brands/{brand_id}/community-platforms", response_model=list[CommunityPlatformOut])
async def community_platforms(s: Read) -> Any:
    """Where a community can be watched, in each realm, or what is missing first."""
    out = []
    for o in sources.offered():
        p = o.profile
        out.append(
            CommunityPlatformOut(
                platform=o.platform,
                realm=o.realm,
                available=p is not None,
                name=p.name if p else None,
                place=CommunityPlaceOut(**vars(p.place)) if p and p.place else None,
                posting=p.posting if p else None,
                ai_replies=p.ai_replies if p else None,
                missing=o.missing,
            )
        )
    return out


@router.get("/brands/{brand_id}/community-sources", response_model=list[CommunitySourceOut])
async def list_sources(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.listed(session, s.brand_id)


@router.post(
    "/brands/{brand_id}/community-sources", response_model=CommunitySourceOut, status_code=201
)
async def add_source(body: CommunitySourceIn, s: Manage, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.add(
            session,
            s.ctx,
            s.brand_id,
            name=body.name,
            platform=body.platform,
            realm=body.realm,
            place=body.place,
            terms=list(body.terms),
            rules=_rules(body.rules),
        )


@router.get("/brands/{brand_id}/community-sources/{source_id}", response_model=CommunitySourceOut)
async def get_source(source_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.get(session, s.brand_id, source_id)


@router.patch("/brands/{brand_id}/community-sources/{source_id}", response_model=CommunitySourceOut)
async def change_source(
    source_id: UUID, body: CommunitySourceChangeIn, s: Manage, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await sources.change(
            session,
            s.ctx,
            s.brand_id,
            source_id,
            terms=list(body.terms) if body.terms is not None else None,
            rules=_rules(body.rules) if body.rules is not None else None,
            status=body.status,
        )


class CommunityDiscoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(7, ge=1, le=discovery.MAX_DAYS, description="How far back to read.")


class CommunityFoundOut(BaseModel):
    new: int
    known: int = Field(description="Threads read again: their engagement was updated.")
    pages_read: int
    pages_refused: int = Field(description="Pages robots.txt does not allow us to read.")


class CommunityThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source_id: UUID
    platform: SourcePlatform
    platform_ref: str
    url: str
    title: str
    text: str
    author_handle: str
    posted_at: datetime
    engagement: dict[str, int] = Field(
        description="What the platform reported at the last read; missing is left out."
    )
    first_seen_at: datetime
    last_seen_at: datetime
    page_read: bool = Field(description="The text is the page's own, read where allowed.")
    page_note: str | None
    relevance: int = Field(description="0 to 100, scored in code from the brand's topics.")
    intent: Intent
    matched: list[str] = Field(description="The topics it names (term:, product:, category:).")
    score_rule: str
    status: ThreadStatus
    data_realm: str


class CommunityThreadStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ThreadStatus


@router.post(
    "/brands/{brand_id}/community-sources/{source_id}/discover", response_model=CommunityFoundOut
)
async def discover(source_id: UUID, body: CommunityDiscoverIn, s: Manage, maker: Maker) -> Any:
    """Read the source now. Threads are kept once; web pages are read only where their
    robots.txt allows."""
    async with tenant_session(s.ctx, maker) as session:
        source = await sources.get(session, s.brand_id, source_id)
        # Twins return the whole text; a live web result's page is read for it.
        pages = None
        if source.platform == "web" and source.data_realm == "live":
            pages = PageFetcher(allow_private=get_settings().research_fetch_allow_private)
        found = await discovery.discover(
            session, s.ctx, s.brand_id, source_id, days=body.days, pages=pages
        )
        return CommunityFoundOut(**vars(found))


@router.get("/brands/{brand_id}/community-threads", response_model=list[CommunityThreadOut])
async def list_threads(
    s: Read,
    maker: Maker,
    source_id: UUID | None = None,
    intent: Annotated[Intent | None, Query()] = None,
    status: Annotated[ThreadStatus | None, Query()] = None,
    min_relevance: Annotated[int, Query(ge=0, le=100)] = 0,
) -> Any:
    """Most relevant first, then newest (at most 200)."""
    async with tenant_session(s.ctx, maker) as session:
        return await discovery.listed(
            session,
            s.brand_id,
            source_id=source_id,
            intent=intent,
            status=status,
            min_relevance=min_relevance,
        )


@router.get("/brands/{brand_id}/community-threads/{thread_id}", response_model=CommunityThreadOut)
async def get_thread(thread_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await discovery.get(session, s.brand_id, thread_id)


@router.post(
    "/brands/{brand_id}/community-threads/{thread_id}/status", response_model=CommunityThreadOut
)
async def set_thread_status(
    thread_id: UUID, body: CommunityThreadStatusIn, s: Manage, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await discovery.set_status(session, s.ctx, s.brand_id, thread_id, body.status)


class CommunityDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_DRAFT)
    claim_ids: list[UUID] = Field(default_factory=list, max_length=30)


class CommunityDraftChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(None, min_length=1, max_length=MAX_DRAFT)
    claim_ids: list[UUID] | None = Field(None, max_length=30)
    status: Literal["draft", "discarded"] | None = None


class CommunityQaFinding(BaseModel):
    check: str
    detail: str


class CommunityQaOut(BaseModel):
    passed: bool
    checks: list[str]
    findings: list[CommunityQaFinding]


class CommunityDraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    thread_id: UUID
    source_id: UUID
    text: str
    claim_ids: list[UUID]
    written_by: Writer
    agent_execution_id: UUID | None
    created_by: UUID | None
    edited_by: UUID | None
    qa_passed: bool
    qa: CommunityQaOut
    qa_at: datetime
    status: DraftStatus
    data_realm: str
    created_at: datetime


@router.post(
    "/brands/{brand_id}/community-threads/{thread_id}/drafts",
    response_model=CommunityDraftOut,
    status_code=201,
)
async def write_draft(thread_id: UUID, body: CommunityDraftIn, s: Manage, maker: Maker) -> Any:
    """A person's draft reply; the QA checks run as it is saved."""
    async with tenant_session(s.ctx, maker) as session:
        return await drafts.write(
            session, s.ctx, s.brand_id, thread_id, text=body.text, claim_ids=body.claim_ids
        )


@router.get("/brands/{brand_id}/community-drafts", response_model=list[CommunityDraftOut])
async def list_drafts(s: Read, maker: Maker, thread_id: UUID | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await drafts.listed(session, s.brand_id, thread_id)


@router.get("/brands/{brand_id}/community-drafts/{draft_id}", response_model=CommunityDraftOut)
async def get_draft(draft_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await drafts.get(session, s.brand_id, draft_id)


@router.patch("/brands/{brand_id}/community-drafts/{draft_id}", response_model=CommunityDraftOut)
async def change_draft(
    draft_id: UUID, body: CommunityDraftChangeIn, s: Manage, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await drafts.edit(
            session,
            s.ctx,
            s.brand_id,
            draft_id,
            text=body.text,
            claim_ids=body.claim_ids,
            status=body.status,
        )


class CommunityApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: IdemKey


class CommunityPostedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=12, max_length=1000, description="Where you posted it.")


class CommunityExternalReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    draft_id: UUID
    thread_id: UUID
    source_id: UUID
    mode: ExternalMode = Field(
        description="api: posted through the Action Gateway; person: a person posts it and "
        "pastes the link."
    )
    text: str
    written_by: Writer
    requester_type: Literal["user", "agent"]
    requested_by: UUID | None
    approved_by: UUID | None
    routine: bool
    status: ExternalStatus
    attempts: int
    integration_account_id: UUID | None
    action_request_id: UUID | None
    external_id: str | None
    url: str | None
    verified_at: datetime | None
    posted_by: UUID | None
    posted_at: datetime | None
    reason: str | None
    data_realm: str
    created_at: datetime


@router.post(
    "/brands/{brand_id}/community-drafts/{draft_id}/approve",
    response_model=CommunityExternalReplyOut,
    status_code=201,
    responses={200: {"model": CommunityExternalReplyOut, "description": "Replay of the same key."}},
)
async def approve_draft(
    draft_id: UUID, body: CommunityApproveIn, s: Manage, maker: Maker, response: Response
) -> Any:
    """A person other than its writer approves a draft that passed QA, for posting. The same
    key returns the same reply (200)."""
    async with tenant_session(s.ctx, maker) as session:
        seen = await external.by_key(session, body.idempotency_key) is not None
        row = await external.approve(session, s.ctx, s.brand_id, draft_id, body.idempotency_key)
    if seen:
        response.status_code = 200
    return row


@router.get("/brands/{brand_id}/external-replies", response_model=list[CommunityExternalReplyOut])
async def list_external_replies(s: Read, maker: Maker, thread_id: UUID | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await external.listed(session, s.brand_id, thread_id)


@router.get(
    "/brands/{brand_id}/external-replies/{reply_id}", response_model=CommunityExternalReplyOut
)
async def get_external_reply(reply_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await external.get(session, s.brand_id, reply_id)


@router.post(
    "/brands/{brand_id}/external-replies/{reply_id}/post",
    response_model=CommunityExternalReplyOut,
)
async def post_external_reply(
    reply_id: UUID, s: Manage, maker: Maker, store: Store, tokens: Tokens
) -> Any:
    """Post an approved reply now through the Action Gateway (where the platform's API
    allows it), or say why it waits."""
    async with stepped_session(s.ctx, maker) as session:
        row = await external.get(session, s.brand_id, reply_id)
        await external.attempt(session, s.ctx, store, tokens, row.id, steps=True)
        return await external.get(session, s.brand_id, reply_id)


@router.post(
    "/brands/{brand_id}/external-replies/{reply_id}/posted",
    response_model=CommunityExternalReplyOut,
)
async def record_posted(reply_id: UUID, body: CommunityPostedIn, s: Manage, maker: Maker) -> Any:
    """A person posted it themselves: the link they paste is recorded."""
    async with tenant_session(s.ctx, maker) as session:
        return await external.record_posted(session, s.ctx, s.brand_id, reply_id, body.url)


class CommunityReplyNumbersOut(BaseModel):
    """A posted reply's numbers (backlog 6.8.5): each a ``MetricValue`` from the registry,
    with the observations it used, the stored platform responses and the data source."""

    as_of: date | None = Field(description="The day the platform's numbers are as of.")
    values: list[MetricValue]
    observations: list[ObservationOut]
    runs: list[SyncRunOut] = Field(description="The platform responses, stored unchanged.")
    source: SourceOut | None


@router.get(
    "/brands/{brand_id}/external-replies/{reply_id}/numbers",
    response_model=CommunityReplyNumbersOut,
)
async def external_reply_numbers(reply_id: UUID, s: Analytics, maker: Maker) -> Any:
    now = datetime.now(UTC)
    async with tenant_session(s.ctx, maker) as session:
        found = await external.numbers(session, s.brand_id, reply_id, now.date())
        return CommunityReplyNumbersOut(
            as_of=found.as_of,
            values=found.values,
            observations=[ObservationOut.model_validate(o) for o in found.observations],
            runs=[SyncRunOut.model_validate(r) for r in found.runs],
            source=source_out(found.source, now) if found.source is not None else None,
        )
