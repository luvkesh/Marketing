"""Influencer finder (growth backlog EG.4, ``mos.creators.service``). Finding, reading and
deciding about creators, and drafting messages, need ``knowledge.write``; reading needs
``brand.read``. Nothing here sends a message: a person sends it from their own account."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creators import service
from mos.creators.models import MAX_MESSAGE, Creator
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["creators"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Status = Literal["new", "shortlisted", "contacted", "dismissed"]


class CreatorOut(BaseModel):
    id: UUID
    platform: str
    handle: str
    display_name: str
    bio: str
    found_by: str
    topics: list[str]
    creator_topics: list[str]
    followers: int | None = Field(description="None when the platform returned no count.")
    media_count: int | None
    avg_likes: int | None
    avg_comments: int | None
    audience_country: str | None
    read_at: datetime | None
    engagement_rate: MetricValue
    fit_score: int | None
    fit_rule: str
    fit_detail: dict[str, Any]
    status: Status
    note: str | None
    data_realm: str
    created_at: datetime


class DecisionIn(BaseModel):
    status: Literal["new", "shortlisted", "dismissed"]
    note: str | None = Field(default=None, max_length=1000)


class OutreachOut(BaseModel):
    id: UUID
    creator_id: UUID
    message: str
    rule: str
    label: str
    status: Literal["draft", "sent", "dismissed"]
    created_by: UUID
    sent_by: UUID | None
    sent_at: datetime | None
    created_at: datetime


class OutreachIn(BaseModel):
    message: str | None = Field(default=None, max_length=MAX_MESSAGE)
    status: Literal["draft", "sent", "dismissed"] | None = Field(
        default=None, description="sent: you sent it yourself, from your own account."
    )


def _rate(row: Creator) -> MetricValue:
    reason = row.fit_detail.get("engagement_reason") if row.fit_detail else None
    if row.engagement_rate is None:
        return MetricValue(
            kpi="creator_engagement_rate",
            version=1,
            status="unavailable",
            value=None,
            unit="percent",
            classification="unavailable",
            reason=reason or "Not read yet.",
            data_realm=row.data_realm,
        )
    return MetricValue(
        kpi="creator_engagement_rate",
        version=1,
        status="ok",
        # Stored to 0.0001; shown to 0.01 ("4.89%"), which is all a person can use.
        value=str(row.engagement_rate.quantize(Decimal("0.01"))),
        unit="percent",
        classification="calculated",
        notes=["(likes + comments per post) / followers * 100, from the platform's counts"],
        data_realm=row.data_realm,
    )


def creator_out(row: Creator) -> CreatorOut:
    return CreatorOut(
        id=row.id,
        platform=row.platform,
        handle=row.handle,
        display_name=row.display_name,
        bio=row.bio,
        found_by=row.found_by,
        topics=list(row.topics),
        creator_topics=list(row.creator_topics),
        followers=row.followers,
        media_count=row.media_count,
        avg_likes=row.avg_likes,
        avg_comments=row.avg_comments,
        audience_country=row.audience_country,
        read_at=row.read_at,
        engagement_rate=_rate(row),
        fit_score=row.fit_score,
        fit_rule=row.fit_rule,
        fit_detail=row.fit_detail,
        status=row.status,
        note=row.note,
        data_realm=row.data_realm,
        created_at=row.created_at,
    )


@router.get("/creators", response_model=list[CreatorOut])
async def list_creators(
    s: Read,
    maker: Maker,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Any:
    """Best fit first, one page at a time; ``/creators/count`` says how many there are."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.listed(session, s.brand_id, status, limit=limit, offset=offset)
        return [creator_out(r) for r in rows]


class CreatorCountOut(BaseModel):
    count: int


@router.get("/creators/count", response_model=CreatorCountOut)
async def count_creators(s: Read, maker: Maker, status: Status | None = None) -> Any:
    """How many creators the same filter as the list covers."""
    async with tenant_session(s.ctx, maker) as session:
        return CreatorCountOut(count=await service.counted(session, s.brand_id, status))


@router.post("/creators", response_model=CreatorOut, status_code=201)
async def add_creator(body: service.AddIn, s: Write, maker: Maker) -> Any:
    """Adds a creator by public handle and reads its counts. 422 ``no_read_connector`` for a
    live brand without the access; 409 ``creator_exists``."""
    async with tenant_session(s.ctx, maker) as session:
        return creator_out(await service.add(session, s.ctx, s.brand_id, body))


@router.post("/creators/search", response_model=list[CreatorOut])
async def search_creators(body: service.SearchIn, s: Write, maker: Maker) -> Any:
    """Searches the platform's creator directory; returns the creators new to the list."""
    async with tenant_session(s.ctx, maker) as session:
        return [creator_out(r) for r in await service.search(session, s.ctx, s.brand_id, body)]


@router.get("/creators/{creator_id}", response_model=CreatorOut)
async def get_creator(creator_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return creator_out(await service.current(session, s.brand_id, creator_id))


@router.post("/creators/{creator_id}/read", response_model=CreatorOut)
async def read_creator(creator_id: UUID, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return creator_out(await service.refresh(session, s.ctx, s.brand_id, creator_id))


@router.post("/creators/{creator_id}/decision", response_model=CreatorOut)
async def decide_creator(creator_id: UUID, body: DecisionIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.decide(session, s.ctx, s.brand_id, creator_id, body.status, body.note)
        return creator_out(row)


@router.post("/creators/{creator_id}/outreach", response_model=OutreachOut, status_code=201)
async def draft_outreach(creator_id: UUID, s: Write, maker: Maker) -> Any:
    """Drafts a message for you to send from your own account; it is never sent from here."""
    async with tenant_session(s.ctx, maker) as session:
        return await service.draft(session, s.ctx, s.brand_id, creator_id)


@router.get("/creator-outreach", response_model=list[OutreachOut])
async def list_outreach(s: Read, maker: Maker, creator_id: UUID | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await service.outreach_of(session, s.brand_id, creator_id)


@router.patch("/creator-outreach/{outreach_id}", response_model=OutreachOut)
async def change_outreach(outreach_id: UUID, body: OutreachIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await service.change_outreach(
            session, s.ctx, s.brand_id, outreach_id, message=body.message, status=body.status
        )
