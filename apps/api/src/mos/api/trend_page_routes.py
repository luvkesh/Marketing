"""From trend to page (backlog 6.9.2, ``mos.website.trend_flow``): a trend opportunity's
page, from its brief to the site. Starting one plans a calendar entry and drafts a brief
(``planning.write`` and ``creative.write``); reading needs ``brand.read``; going on with the
next step needs ``creative.write`` (publishing a page also ``actions.execute``)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.website import trend_flow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["website"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Plan = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Stage = Literal[trend_flow.STAGES]  # type: ignore[valid-type]


class TrendPageIn(BaseModel):
    site_id: UUID
    objective_id: UUID | None = Field(
        default=None, description="Default: the first objective the opportunity names."
    )
    kpi_key: str = Field(default=trend_flow.DEFAULT_KPI, min_length=1, max_length=60)
    planned_local: datetime | None = Field(
        default=None,
        description="Wall-clock time in the brand's time zone. Default: the next full hour.",
    )
    audience_segment_id: UUID | None = None


class TrendPageOut(BaseModel):
    id: UUID
    opportunity_id: UUID
    topic: str
    evidence: str | None = Field(description="The trend's numbers in words.")
    site_id: UUID
    calendar_entry_id: UUID
    started_by: UUID
    started_at: datetime
    stage: Stage
    next_step: str | None = Field(description="What going on does now; null while it waits.")
    waiting: str | None = Field(description="What it waits for, in words.")
    brief_id: UUID | None
    brief_status: str | None
    production_id: UUID | None
    master_content_id: UUID | None
    master_status: str | None
    post_production_id: UUID | None
    adaptation_id: UUID | None
    adaptation_status: str | None
    site_change_id: UUID | None
    site_change_status: str | None
    path: str | None
    url: str | None = Field(description="The page's public address once verified.")
    verified_at: datetime | None
    data_realm: str


def trend_page_out(p: trend_flow.Progress) -> TrendPageOut:
    def of(row: Any, name: str) -> Any:
        return getattr(row, name) if row is not None else None

    return TrendPageOut(
        id=p.page.id,
        opportunity_id=p.page.opportunity_id,
        topic=p.opportunity.topic,
        evidence=p.opportunity.description,
        site_id=p.page.site_id,
        calendar_entry_id=p.page.calendar_entry_id,
        started_by=p.page.started_by,
        started_at=p.page.created_at,
        stage=p.stage,
        next_step=p.next_step,
        waiting=p.waiting,
        brief_id=of(p.brief, "id"),
        brief_status=of(p.brief, "status"),
        production_id=of(p.production, "id"),
        master_content_id=of(p.master, "id"),
        master_status=of(p.master, "status"),
        post_production_id=of(p.post_production, "id"),
        adaptation_id=of(p.post, "id"),
        adaptation_status=of(p.post, "status"),
        site_change_id=of(p.change, "id"),
        site_change_status=of(p.change, "status"),
        path=of(p.change, "path"),
        url=of(p.change, "url"),
        verified_at=of(p.change, "verified_at"),
        data_realm=p.page.data_realm,
    )


@router.post(
    "/opportunities/{opportunity_id}/trend-page", response_model=TrendPageOut, status_code=201
)
async def start_trend_page(
    opportunity_id: UUID, body: TrendPageIn, s: Plan, maker: Maker
) -> TrendPageOut:
    """Plans a blog post on the site for a trend opportunity (new or accepted; it becomes
    planned) and drafts its brief from the trend. One per opportunity (409
    ``page_exists``)."""
    async with tenant_session(s.ctx, maker) as session:
        page = await trend_flow.start(
            session,
            s.ctx,
            s.brand_id,
            opportunity_id,
            trend_flow.StartIn(
                site_id=body.site_id,
                objective_id=body.objective_id,
                kpi_key=body.kpi_key,
                planned_local=body.planned_local,
                audience_segment_id=body.audience_segment_id,
            ),
        )
        return trend_page_out(await trend_flow.progress(session, page))


@router.get("/trend-pages", response_model=list[TrendPageOut])
async def list_trend_pages(s: Read, maker: Maker) -> list[TrendPageOut]:
    """Newest first, each with its stage."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            trend_page_out(await trend_flow.progress(session, page))
            for page in await trend_flow.listed(session, s.brand_id)
        ]


@router.get("/opportunities/{opportunity_id}/trend-page", response_model=TrendPageOut)
async def get_trend_page(opportunity_id: UUID, s: Read, maker: Maker) -> TrendPageOut:
    async with tenant_session(s.ctx, maker) as session:
        page = await trend_flow.get(session, s.brand_id, opportunity_id)
        return trend_page_out(await trend_flow.progress(session, page))


@router.post("/opportunities/{opportunity_id}/trend-page/proceed", response_model=TrendPageOut)
async def proceed_trend_page(
    opportunity_id: UUID, s: Write, maker: Maker, store: Store
) -> TrendPageOut:
    """Does the next step that needs no decision, as the person asking (409 ``waiting``
    while a person has to decide or a writer is at work)."""
    async with tenant_session(s.ctx, maker) as session:
        page = await trend_flow.get(session, s.brand_id, opportunity_id)
        return trend_page_out(await trend_flow.proceed(session, s.ctx, store, page))
