"""Queries the site's pages compete for, and queries no page fits (backlog 6.10.3), computed
in code from the brand's stored Search Console rows per query and page. Each names its
query and pages with their numbers. Reading needs ``knowledge.read``; detecting and
dismissing are research, ``knowledge.write``. Making an opportunity from one is in the
opportunity routes (``planning.write``)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.measurement import query_overlaps
from mos.measurement.values import MetricValue
from mos.research import query_pages
from mos.research.models import QueryPageSignal
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["research"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
SignalKind = Literal["overlap", "gap"]
SignalStatus = Literal["new", "dismissed", "used"]


class ShareOut(BaseModel):
    """The page's part of the query's listed impressions, computed in code."""

    value: Decimal = Field(description="0 to 1; 0.25 is 25%.")
    classification: Literal["calculated"] = "calculated"
    methodology: str


class QueryPageOut(BaseModel):
    url: str
    days: int = Field(description="Days of the window Search Console listed this page.")
    competes: bool = Field(description="Enough of the impressions, in the first 20 results.")
    share: ShareOut
    values: list[MetricValue] = Field(
        description="The page's clicks, impressions and average position for the query."
    )


class QuerySignalOut(BaseModel):
    id: UUID
    source: Literal["search_console"]
    data_source_id: UUID
    kind: SignalKind = Field(
        description="overlap: two or more pages compete; gap: no page is in the first 20."
    )
    query: str
    window_start: date
    window_end: date
    totals: list[MetricValue] = Field(
        description="The query's clicks, impressions and position over its listed pages."
    )
    pages: list[QueryPageOut] = Field(description="Most impressions first.")
    provisional: bool = Field(description="The source may still revise these numbers.")
    methodology: str
    status: SignalStatus
    status_reason: str | None
    data_realm: str
    computed_at: datetime
    evidence: str = Field(description="The query and pages with their numbers, in words.")


class DetectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    realm: Literal["live", "demo", "test"] = "live"
    data_source_id: UUID | None = Field(default=None, description="Only this source's rows.")


class SourceComparisonOut(BaseModel):
    data_source_id: UUID
    window_start: date
    window_end: date
    provisional: bool
    considered: int = Field(description="Queries with enough listed impressions, not branded.")


class DetectOut(BaseModel):
    sources: list[SourceComparisonOut]
    created: list[QuerySignalOut]
    unchanged: int = Field(description="Queries of these windows already kept.")
    window_days: int
    min_impressions: int
    min_share: Decimal
    min_page_impressions: int
    compete_position: Decimal
    gap_position: Decimal
    methodology: str
    notes: list[str]


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)


def signal_out(signal: QueryPageSignal) -> QuerySignalOut:
    return QuerySignalOut.model_validate(
        {
            **{k: getattr(signal, k) for k in QuerySignalOut.model_fields if hasattr(signal, k)},
            "pages": [
                {
                    "url": p["url"],
                    "days": p["days"],
                    "competes": p["competes"],
                    "share": {"value": p["share"], "methodology": signal.methodology},
                    "values": p["values"],
                }
                for p in signal.pages
            ],
            "evidence": query_pages.sentence(signal),
        }
    )


@router.get("/query-pages", response_model=list[QuerySignalOut])
async def list_query_pages(
    s: Read,
    maker: Maker,
    kind: SignalKind | None = None,
    status: SignalStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=query_pages.MAX_LIST)] = 50,
) -> list[QuerySignalOut]:
    """Newest window first, then the queries with most impressions."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            signal_out(q)
            for q in await query_pages.signals(
                session, s.brand_id, kind=kind, status=status, limit=limit
            )
        ]


@router.post("/query-pages/detect", response_model=DetectOut)
async def detect_query_pages(body: DetectIn, s: Write, maker: Maker) -> DetectOut:
    """Reads each Search Console account's newest 28 days of rows per query and page (409
    ``no_query_page_data`` without any, ``not_enough_days`` without rows on each day). Kept
    once per query and window."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        found = await query_pages.detect(
            session,
            s.ctx,
            s.brand_id,
            today=datetime.now(UTC).date(),
            realm=body.realm,
            data_source_id=body.data_source_id,
        )
        notes = sorted({n for c in found.comparisons for n in c.notes})
        return DetectOut(
            sources=[
                SourceComparisonOut(
                    data_source_id=c.data_source_id,
                    window_start=c.window.start,
                    window_end=c.window.end,
                    provisional=c.provisional,
                    considered=c.considered,
                )
                for c in found.comparisons
            ],
            created=[signal_out(q) for q in found.created],
            unchanged=found.unchanged,
            window_days=query_overlaps.WINDOW_DAYS,
            min_impressions=query_overlaps.MIN_IMPRESSIONS,
            min_share=query_overlaps.MIN_SHARE,
            min_page_impressions=query_overlaps.MIN_PAGE_IMPRESSIONS,
            compete_position=query_overlaps.COMPETE_POSITION,
            gap_position=query_overlaps.GAP_POSITION,
            methodology=query_overlaps.METHODOLOGY,
            notes=notes,
        )


@router.get("/query-pages/{query_page_id}", response_model=QuerySignalOut)
async def get_query_page(query_page_id: UUID, s: Read, maker: Maker) -> QuerySignalOut:
    async with tenant_session(s.ctx, maker) as session:
        return signal_out(await query_pages.get(session, s.brand_id, query_page_id))


@router.post("/query-pages/{query_page_id}/dismiss", response_model=QuerySignalOut)
async def dismiss_query_page(
    query_page_id: UUID, body: DismissIn, s: Write, maker: Maker
) -> QuerySignalOut:
    async with tenant_session(s.ctx, maker) as session:
        return signal_out(
            await query_pages.dismiss(session, s.ctx, s.brand_id, query_page_id, body.reason)
        )
