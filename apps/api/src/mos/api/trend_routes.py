"""Trend signals (backlog 6.9.1): the brand's rising and emerging searches, computed in code
from its stored Search Console numbers. Reading needs ``knowledge.read``; detecting and
dismissing are research, ``knowledge.write``. Making an opportunity from a trend is in the
opportunity routes (``planning.write``)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.measurement import search_trends
from mos.research import trends
from mos.research.models import TrendSignal
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["research"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
TrendStatus = Literal["new", "dismissed", "used"]


class TrendOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source: Literal["search_console"]
    data_source_id: UUID
    term: str
    kind: Literal["rising", "emerging"]
    measure: Literal["impressions"]
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    current_value: int
    current_days: int = Field(description="Days of the newer window the source listed it.")
    previous_value: int | None = Field(
        description="Null: not listed in the previous window, which is not zero."
    )
    previous_days: int
    growth: Decimal | None = Field(description="(current - previous) / previous; 1.25 is +125%.")
    growth_reason: str | None = Field(description="Why growth is unavailable.")
    clicks: int | None = Field(description="Clicks in the newer window.")
    previous_clicks: int | None
    position: str | None = Field(
        description="The site's average position in the newer window, impression-weighted."
    )
    previous_position: str | None
    provisional: bool = Field(description="The source may still revise these numbers.")
    methodology: str
    status: TrendStatus
    status_reason: str | None
    data_realm: str
    computed_at: datetime
    evidence: str = Field(description="The numbers it rests on, in words.")


class DetectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    realm: Literal["live", "demo", "test"] = "live"
    data_source_id: UUID | None = Field(
        default=None, description="Use one source when several report the brand's queries."
    )


class DetectOut(BaseModel):
    data_source_id: UUID
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    provisional: bool
    considered: int = Field(
        description="Queries listed every day of the newer window with enough impressions."
    )
    partial: int = Field(description="Of those, listed on only some days of the week before.")
    created: list[TrendOut]
    unchanged: int = Field(description="Trends of this window already kept.")
    min_impressions: int
    min_growth: Decimal
    methodology: str
    notes: list[str]


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)


def trend_out(signal: TrendSignal) -> TrendOut:
    current = signal.detail.get("current", {})
    previous = signal.detail.get("previous", {})
    return TrendOut.model_validate(
        {
            **{k: getattr(signal, k) for k in TrendOut.model_fields if hasattr(signal, k)},
            "clicks": current.get("clicks"),
            "previous_clicks": previous.get("clicks"),
            "position": current.get("position"),
            "previous_position": previous.get("position"),
            "evidence": trends.sentence(signal),
        }
    )


@router.get("/trends", response_model=list[TrendOut])
async def list_trends(
    s: Read,
    maker: Maker,
    status: TrendStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=trends.MAX_LIST)] = 50,
) -> list[TrendOut]:
    """Newest window first, then by the newer window's impressions."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            trend_out(t)
            for t in await trends.signals(session, s.brand_id, status=status, limit=limit)
        ]


@router.post("/trends/detect", response_model=DetectOut)
async def detect_trends(body: DetectIn, s: Write, maker: Maker) -> DetectOut:
    """Compares the newest two weeks of the brand's Search Console queries (409
    ``not_enough_days`` without rows on each of the 14 days). Kept once per window."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        found = await trends.detect(
            session,
            s.ctx,
            s.brand_id,
            today=await trends.brand_today(session, s.brand_id),
            realm=body.realm,
            data_source_id=body.data_source_id,
        )
        c = found.comparison
        return DetectOut(
            data_source_id=c.data_source_id,
            current_start=c.current.start,
            current_end=c.current.end,
            previous_start=c.previous.start,
            previous_end=c.previous.end,
            provisional=c.provisional,
            considered=c.considered,
            partial=c.partial,
            created=[trend_out(t) for t in found.created],
            unchanged=found.unchanged,
            min_impressions=search_trends.MIN_IMPRESSIONS,
            min_growth=search_trends.MIN_GROWTH,
            methodology=c.methodology,
            notes=c.notes,
        )


@router.get("/trends/{trend_id}", response_model=TrendOut)
async def get_trend(trend_id: UUID, s: Read, maker: Maker) -> TrendOut:
    async with tenant_session(s.ctx, maker) as session:
        return trend_out(await trends.get(session, s.brand_id, trend_id))


@router.post("/trends/{trend_id}/dismiss", response_model=TrendOut)
async def dismiss_trend(trend_id: UUID, body: DismissIn, s: Write, maker: Maker) -> TrendOut:
    async with tenant_session(s.ctx, maker) as session:
        return trend_out(await trends.dismiss(session, s.ctx, s.brand_id, trend_id, body.reason))
