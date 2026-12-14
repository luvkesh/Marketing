"""Search Console queries (backlog 3.1.6): a brand's search terms and per-query reports.

Reading needs ``analytics.read``; computing a report too, as a KPI calculation does. Search
terms are measurement settings, set by people with ``data.manage``.
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.measurement import search_queries
from mos.measurement.models import SearchQueryReport, SearchTerm
from mos.tenancy.models import Brand

router = APIRouter(
    prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/measurement", tags=["measurement"]
)
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("data.manage"))]


class SearchTermIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    term: str = Field(
        min_length=2,
        max_length=200,
        description="Stored case-folded with single spaces; 2 to 100 characters then.",
    )


class SearchTermOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    term: str
    created_by: UUID
    created_at: datetime
    archived_at: datetime | None


class SearchQueryReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_start: date
    period_end: date
    realm: Literal["live", "demo", "test"] = Field(
        default="live", description="Demo and live data are never combined."
    )
    data_source_id: UUID | None = Field(
        default=None, description="Use one source when several report the same queries."
    )


class SearchQueryRowOut(BaseModel):
    query: str
    clicks: int
    impressions: int
    ctr: str | None = Field(description="Percent, 2 decimals; null without impressions.")
    position: str | None = Field(description="Impression-weighted; null without impressions.")
    days: int = Field(description="Days on which Search Console listed the query.")
    branded: bool | None = Field(description="Null when the brand has no search terms.")


class SearchQueryTotalsOut(BaseModel):
    queries: int
    clicks: int
    impressions: int
    ctr: str | None
    position: str | None


class SearchQueryReportTotals(BaseModel):
    all: SearchQueryTotalsOut
    branded: SearchQueryTotalsOut | None = Field(description="Null without search terms.")
    non_branded: SearchQueryTotalsOut | None = Field(description="Null without search terms.")


class SearchQueryReportSummary(BaseModel):
    id: UUID
    period_start: date
    period_end: date
    data_source_id: UUID | None
    data_realm: str
    terms: list[str] = Field(description="The brand's search terms when it was computed.")
    totals: SearchQueryReportTotals
    days_with_data: int
    source_ids: list[UUID]
    provisional: bool
    notes: list[str]
    content_hash: str
    computed_by_type: str
    computed_by_id: UUID | None
    computed_at: datetime


class SearchQueryReportOut(SearchQueryReportSummary):
    rows: list[SearchQueryRowOut] = Field(
        description="The top queries by clicks (at most 200); totals cover every query."
    )


def _summary(report: SearchQueryReport) -> dict[str, Any]:
    return {
        "id": report.id,
        "period_start": report.period_start,
        "period_end": report.period_end,
        "data_source_id": report.data_source_id,
        "data_realm": report.data_realm,
        "terms": report.terms,
        "totals": report.totals,
        "days_with_data": report.days_with_data,
        "source_ids": report.source_ids,
        "provisional": report.provisional,
        "notes": report.notes,
        "content_hash": report.content_hash,
        "computed_by_type": report.computed_by_type,
        "computed_by_id": report.computed_by_id,
        "computed_at": report.computed_at,
    }


def _report_out(report: SearchQueryReport) -> SearchQueryReportOut:
    return SearchQueryReportOut.model_validate({**_summary(report), "rows": report.rows})


@router.get("/search-terms", response_model=list[SearchTermOut])
async def list_terms(s: Read, maker: Maker) -> list[SearchTerm]:
    async with tenant_session(s.ctx, maker) as session:
        return await search_queries.active_terms(session, s.brand_id)


@router.post("/search-terms", response_model=SearchTermOut, status_code=201)
async def add_term(body: SearchTermIn, s: Manage, maker: Maker) -> SearchTerm:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        return await search_queries.add_term(session, s.ctx, s.brand_id, body.term)


@router.post("/search-terms/{term_id}/archive", response_model=SearchTermOut)
async def archive_term(term_id: UUID, s: Manage, maker: Maker) -> SearchTerm:
    async with tenant_session(s.ctx, maker) as session:
        return await search_queries.archive_term(session, s.ctx, s.brand_id, term_id)


@router.post("/search-query-reports", response_model=SearchQueryReportOut, status_code=201)
async def create_report(body: SearchQueryReportIn, s: Read, maker: Maker) -> SearchQueryReportOut:
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        report = await search_queries.create_report(
            session,
            s.ctx,
            s.brand_id,
            period_start=body.period_start,
            period_end=body.period_end,
            realm=body.realm,
            data_source_id=body.data_source_id,
        )
        await session.refresh(report)
        return _report_out(report)


@router.get("/search-query-reports", response_model=list[SearchQueryReportSummary])
async def list_reports(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[SearchQueryReportSummary]:
    async with tenant_session(s.ctx, maker) as session:
        return [
            SearchQueryReportSummary.model_validate(_summary(r))
            for r in await search_queries.reports(session, s.brand_id, limit)
        ]


@router.get("/search-query-reports/{report_id}", response_model=SearchQueryReportOut)
async def get_report(report_id: UUID, s: Read, maker: Maker) -> SearchQueryReportOut:
    async with tenant_session(s.ctx, maker) as session:
        return _report_out(await search_queries.get_report(session, s.brand_id, report_id))
