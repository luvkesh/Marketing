"""Competitor watch (backlog EG.1): what is watched about the brand's competitors, each
reading and the changes found in code. Reading needs ``knowledge.read``; choosing what to
watch, reading now and keeping or dismissing a change need ``knowledge.write`` (as for
research pages)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.competitors import service as watch
from mos.competitors.models import CHANGE_KINDS, CHANGE_STATUSES, WATCH_KINDS, WATCH_STATUSES
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["competitors"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
WatchKind = Literal[WATCH_KINDS]  # type: ignore[valid-type]
WatchStatus = Literal[WATCH_STATUSES]  # type: ignore[valid-type]
ChangeKind = Literal[CHANGE_KINDS]  # type: ignore[valid-type]
ChangeStatus = Literal[CHANGE_STATUSES]  # type: ignore[valid-type]


class WatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competitor_id: UUID
    kind: WatchKind = Field(
        description="page: a public page on the competitor's site; instagram: its Instagram "
        "professional account; ad_link: an ad from Meta's Ad Library or Google's Ads "
        "Transparency Center, pasted by a person."
    )
    target: str = Field(min_length=1, max_length=2000, description="The URL or username.")
    label: str | None = Field(None, max_length=120)
    realm: Literal["live", "demo"] = "live"


class WatchChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: WatchStatus


class WatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    competitor_id: UUID
    kind: WatchKind
    target: str
    label: str | None
    status: WatchStatus
    data_realm: str
    created_by: UUID
    created_at: datetime
    last_read_at: datetime | None


class PriceOut(BaseModel):
    currency: str
    amount_minor: int = Field(description="Integer minor units (paise, cents).")
    context: str = Field(description="The words before the price on the page.")


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    watch_id: UUID
    status: Literal["reading", "read", "failed"]
    capture_id: UUID | None
    read_at: datetime | None
    content_hash: str | None
    title: str | None
    prices: list[PriceOut]
    counts: dict[str, int] = Field(description="Counts the platform gave; missing ones left out.")
    excerpt: str | None
    reason: str | None
    data_realm: str
    created_at: datetime


class ChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    watch_id: UUID
    kind: ChangeKind
    key: str
    before_snapshot_id: UUID | None
    after_snapshot_id: UUID
    detail: dict[str, Any]
    summary: str
    status: ChangeStatus
    decided_by: UUID | None
    decided_at: datetime | None
    data_realm: str
    created_at: datetime


class CheckOut(BaseModel):
    snapshot: SnapshotOut
    changes: list[ChangeOut]


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["kept", "dismissed"]


@router.get("/competitor-watches", response_model=list[WatchOut])
async def list_watches(s: Read, maker: Maker, competitor_id: UUID | None = None) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await watch.listed(session, s.brand_id, competitor_id)


@router.post("/competitor-watches", response_model=WatchOut, status_code=201)
async def add_watch(body: WatchIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await watch.add(
            session,
            s.ctx,
            s.brand_id,
            competitor_id=body.competitor_id,
            kind=body.kind,
            value=body.target,
            label=body.label,
            realm=body.realm,
        )
        await session.refresh(row)
        return row


@router.get("/competitor-watches/{watch_id}", response_model=WatchOut)
async def get_watch(watch_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await watch.get(session, s.brand_id, watch_id)


@router.patch("/competitor-watches/{watch_id}", response_model=WatchOut)
async def change_watch(watch_id: UUID, body: WatchChangeIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await watch.change_status(session, s.ctx, s.brand_id, watch_id, body.status)
        await session.refresh(row)
        return row


@router.post("/competitor-watches/{watch_id}/check", response_model=CheckOut)
async def check_watch(watch_id: UUID, s: Write, maker: Maker, store: Store) -> Any:
    """Reads it now: a twin at once; a live page is asked for and finished by the next
    check once it was read (robots.txt first)."""
    async with tenant_session(s.ctx, maker) as session:
        snap, found = await watch.check(session, s.ctx, store, s.brand_id, watch_id)
        await session.refresh(snap)
        return CheckOut(
            snapshot=SnapshotOut.model_validate(snap),
            changes=[ChangeOut.model_validate(c) for c in found],
        )


@router.get("/competitor-watches/{watch_id}/snapshots", response_model=list[SnapshotOut])
async def list_snapshots(
    watch_id: UUID, s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await watch.snapshots(session, s.brand_id, watch_id, limit)


@router.get("/competitor-changes", response_model=list[ChangeOut])
async def list_changes(
    s: Read,
    maker: Maker,
    status: ChangeStatus | None = None,
    watch_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await watch.changes_listed(
            session, s.brand_id, status=status, watch_id=watch_id, limit=limit
        )


@router.post("/competitor-changes/{change_id}/decision", response_model=ChangeOut)
async def decide_change(change_id: UUID, body: DecisionIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await watch.decide(session, s.ctx, s.brand_id, change_id, body.status)
        await session.refresh(row)
        return row
