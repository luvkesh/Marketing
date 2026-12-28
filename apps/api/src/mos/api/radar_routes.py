"""Spark Radar (``mos.radar.service``): accounts a brand watches, the videos that took off
far above that account's usual views and what was different about them, saved opening
lines, and seven videos planned on them. Watching, reading and saving need
``knowledge.write``; planning videos needs ``creative.write``; reading needs ``brand.read``.
Nothing here posts, messages or pays."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue
from mos.radar import service, spark
from mos.radar.models import RadarAccount, RadarHook, RadarVideo

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["radar"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
Create = Annotated[BrandScope, Depends(brand_scope("creative.write"))]


class RadarAccountOut(BaseModel):
    id: UUID
    platform: str
    handle: str
    display_name: str
    source: Literal["person", "creator", "competitor"]
    status: Literal["active", "paused"]
    followers: int | None = Field(description="None when the platform returned no count.")
    read_at: datetime | None
    read_asked_at: datetime | None = Field(
        description="Set while a live account's read is under way in the connector worker."
    )
    read_problem: str | None
    data_realm: str
    created_at: datetime


class RadarWhyOut(BaseModel):
    trait: str
    text: str


class RadarSparkOut(BaseModel):
    id: UUID
    account_id: UUID
    platform: str
    handle: str
    permalink: str | None
    thumbnail_url: str | None = Field(
        description="A still of the video from the platform; None when it gave none (demo "
        "videos, Instagram images). Instagram's addresses expire: read the account again."
    )
    opening_line: str
    kind: str
    duration_seconds: int | None
    posted_at: datetime
    views: int | None
    likes: int | None
    comments: int | None
    read_at: datetime
    lift: MetricValue
    standout: bool
    why: list[RadarWhyOut]
    why_rule: str
    status: Literal["new", "kept", "dismissed"]
    data_realm: str


class RadarHookOut(BaseModel):
    id: UUID
    text: str
    pattern: str
    pattern_rule: str
    video_id: UUID | None
    came_from: str
    uses: int
    created_at: datetime


class RadarPausedIn(BaseModel):
    paused: bool


class RadarDecisionIn(BaseModel):
    status: Literal["new", "kept", "dismissed"]


class RadarPlannedOut(BaseModel):
    id: UUID
    title: str
    status: str


def account_out(row: RadarAccount) -> RadarAccountOut:
    return RadarAccountOut.model_validate(row, from_attributes=True)


def lift_value(row: RadarVideo) -> MetricValue:
    if row.lift is None:
        return MetricValue(
            kpi="spark_lift",
            version=1,
            status="unavailable",
            value=None,
            unit="ratio",
            classification="unavailable",
            reason=row.lift_reason or "Not read yet.",
            data_realm=row.data_realm,
        )
    return MetricValue(
        kpi="spark_lift",
        version=1,
        status="ok",
        value=str(row.lift),
        unit="ratio",
        classification="calculated",
        notes=[
            "this video's views / the median views of the same account's other videos at"
            " least a day old, from the platform's counts"
        ],
        inputs={"views": str(row.views), "usual_views": str(row.baseline_views)},
        data_realm=row.data_realm,
    )


def spark_out(row: RadarVideo, owner: RadarAccount) -> RadarSparkOut:
    return RadarSparkOut(
        id=row.id,
        account_id=row.account_id,
        platform=row.platform,
        handle=owner.handle,
        permalink=row.permalink,
        thumbnail_url=row.thumbnail_url,
        opening_line=row.opening_line,
        kind=row.kind,
        duration_seconds=row.duration_seconds,
        posted_at=row.posted_at,
        views=row.views,
        likes=row.likes,
        comments=row.comments,
        read_at=row.read_at,
        lift=lift_value(row),
        standout=row.standout,
        why=[RadarWhyOut(**w) for w in row.why],
        why_rule=spark.WHY_RULE,
        status=row.status,
        data_realm=row.data_realm,
    )


def hook_out(row: RadarHook) -> RadarHookOut:
    return RadarHookOut.model_validate(row, from_attributes=True)


@router.get("/radar-accounts", response_model=list[RadarAccountOut])
async def list_accounts(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [account_out(r) for r in await service.accounts(session, s.brand_id)]


@router.post("/radar-accounts", response_model=RadarAccountOut, status_code=201)
async def watch_account(body: service.RadarWatchIn, s: Write, maker: Maker) -> Any:
    """Watches a public account and reads its videos: a demo account at once, a live
    Instagram account in the connector worker (``read_asked_at`` is set until it finishes).
    422 ``no_read_connector`` for a live account without the brand's Instagram connected, or
    a live YouTube channel; 409 ``account_watched``, ``too_many_accounts``."""
    async with tenant_session(s.ctx, maker) as session:
        return account_out(await service.watch(session, s.ctx, s.brand_id, body))


@router.post("/radar-accounts/from-lists", response_model=list[RadarAccountOut])
async def watch_from_lists(s: Write, maker: Maker) -> Any:
    """Watches the brand's creators and competitors' Instagram accounts; returns the new
    ones, not read yet."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.watch_from_lists(session, s.ctx, s.brand_id)
        return [account_out(r) for r in rows]


@router.post("/radar-accounts/{account_id}/read", response_model=RadarAccountOut)
async def read_account(account_id: UUID, s: Write, maker: Maker) -> Any:
    """Reads the account again: a demo account at once; a live one is asked of the connector
    worker (``read_asked_at``), and asking while a read is under way changes nothing."""
    async with tenant_session(s.ctx, maker) as session:
        return account_out(await service.read(session, s.ctx, s.brand_id, account_id))


@router.get("/radar-accounts/{account_id}/videos", response_model=list[RadarSparkOut])
async def list_account_videos(account_id: UUID, s: Read, maker: Maker) -> Any:
    """Every kept video of one watched account, newest first, each with its views and lift
    (``standout`` marks the ones taking off)."""
    async with tenant_session(s.ctx, maker) as session:
        owner, rows = await service.videos_of(session, s.brand_id, account_id)
        return [spark_out(v, owner) for v in rows]


@router.post("/radar-accounts/{account_id}/pause", response_model=RadarAccountOut)
async def pause_account(account_id: UUID, body: RadarPausedIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.pause(session, s.ctx, s.brand_id, account_id, body.paused)
        return account_out(row)


@router.get("/radar-sparks", response_model=list[RadarSparkOut])
async def list_sparks(
    s: Read,
    maker: Maker,
    status: Literal["new", "kept", "dismissed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Any:
    """Standout videos of active accounts, biggest lift first (dismissed ones only when
    asked for)."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.sparks(session, s.brand_id, status=status, limit=limit, offset=offset)
        return [spark_out(v, a) for v, a in rows]


@router.post("/radar-sparks/{video_id}/decision", response_model=RadarSparkOut)
async def decide_spark(video_id: UUID, body: RadarDecisionIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.decide(session, s.ctx, s.brand_id, video_id, body.status)
        return spark_out(row, await service.account(session, s.brand_id, row.account_id))


@router.get("/radar-hooks", response_model=list[RadarHookOut])
async def list_hooks(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [hook_out(r) for r in await service.hooks(session, s.brand_id)]


@router.post("/radar-hooks", response_model=RadarHookOut, status_code=201)
async def save_hook(body: service.RadarHookIn, s: Write, maker: Maker) -> Any:
    """Saves an opening line to build on. 409 ``hook_saved``."""
    async with tenant_session(s.ctx, maker) as session:
        return hook_out(await service.save_hook(session, s.ctx, s.brand_id, body))


@router.delete("/radar-hooks/{hook_id}", status_code=204)
async def delete_hook(hook_id: UUID, s: Write, maker: Maker) -> None:
    async with tenant_session(s.ctx, maker) as session:
        await service.delete_hook(session, s.ctx, s.brand_id, hook_id)


@router.post("/radar-week", response_model=list[RadarPlannedOut], status_code=202)
async def plan_week(body: service.RadarWeekIn, s: Create, maker: Maker) -> Any:
    """Seven new videos the AI director plans, each opening on one of the chosen lines in
    turn; they appear under Videos in a minute or so. 409 ``director_unavailable``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.plan_week(session, s.ctx, s.brand_id, body)
        return [RadarPlannedOut(id=r.id, title=r.title, status=r.status) for r in rows]
