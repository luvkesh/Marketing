"""Landing page tests (growth backlog EG.3, ``mos.page_tests.service``). Making a test,
adding variants (drafted as site changes) and starting it need ``creative.write``; ending
it, which asks for the variants' removal through the Action Gateway, needs
``actions.execute``; results need ``analytics.read``; reading needs ``brand.read``."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.measurement.values import MetricValue
from mos.page_tests import service
from mos.page_tests.models import PageTest, PageTestVariant
from mos.website import sites
from mos.website.models import SiteChange

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["page tests"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Numbers = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]


class VariantOut(BaseModel):
    id: UUID
    position: int
    name: str
    site_change_id: UUID
    change_status: str
    path: str
    url: str | None
    canonical: str | None
    removal_change_id: UUID | None


class PageTestOut(BaseModel):
    id: UUID
    site_id: UUID
    name: str
    hypothesis: str
    original_ref: str
    original_path: str
    original_url: str
    kpi_key: str
    kpi_version: int
    baseline: str
    minimum_detectable_effect: str
    alpha: str
    power: str
    max_days: int
    required_sessions: int | None = Field(description="Sessions each page needs; set at start.")
    sample_size_method: str | None
    status: Literal["draft", "running", "ended"]
    started_at: datetime | None
    ended_at: datetime | None
    conclusion: dict[str, Any] | None
    winner_variant_id: UUID | None
    winner_change_id: UUID | None
    created_by: UUID
    data_realm: str
    created_at: datetime
    variants: list[VariantOut]


class EndIn(BaseModel):
    accept_variant_id: UUID | None = Field(
        default=None, description="The variant the results name as better, to copy it."
    )


class PageResultOut(BaseModel):
    variant_id: UUID | None = Field(description="None for the original.")
    name: str
    url: str | None
    sessions: MetricValue
    key_events: MetricValue
    rate: MetricValue
    p_value: float | None
    adjusted_p_value: float | None = Field(description="Holm-adjusted over the variants.")
    difference: float | None = Field(description="Percentage points against the original.")


class ResultsOut(BaseModel):
    method: str
    window_start: date | None
    window_end: date | None
    required_sessions: int | None
    conclusion: service.Conclusion
    reason: str | None
    winner_variant_id: UUID | None
    account_id: UUID | None
    pages: list[PageResultOut]


def _variant_out(v: PageTestVariant, change: SiteChange | None) -> VariantOut:
    return VariantOut(
        id=v.id,
        position=v.position,
        name=v.name,
        site_change_id=v.site_change_id,
        change_status=change.status if change else "unknown",
        path=change.path if change else "",
        url=change.url if change else None,
        canonical=(change.fields or {}).get("canonical") if change else None,
        removal_change_id=v.removal_change_id,
    )


async def _out(session: Any, row: PageTest) -> PageTestOut:
    variants = await service.variants_of(session, row.id)
    found = {v.site_change_id: await session.get(SiteChange, v.site_change_id) for v in variants}
    return PageTestOut(
        id=row.id,
        site_id=row.site_id,
        name=row.name,
        hypothesis=row.hypothesis,
        original_ref=row.original_ref,
        original_path=row.original_path,
        original_url=row.original_url,
        kpi_key=row.kpi_key,
        kpi_version=row.kpi_version,
        baseline=str(row.baseline),
        minimum_detectable_effect=str(row.minimum_detectable_effect),
        alpha=str(row.alpha),
        power=str(row.power),
        max_days=row.max_days,
        required_sessions=row.required_sessions,
        sample_size_method=row.sample_size_method,
        status=row.status,
        started_at=row.started_at,
        ended_at=row.ended_at,
        conclusion=row.conclusion,
        winner_variant_id=row.winner_variant_id,
        winner_change_id=row.winner_change_id,
        created_by=row.created_by,
        data_realm=row.data_realm,
        created_at=row.created_at,
        variants=[_variant_out(v, found.get(v.site_change_id)) for v in variants],
    )


@router.get("/page-tests", response_model=list[PageTestOut])
async def list_page_tests(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [await _out(session, r) for r in await service.listed(session, s.brand_id)]


@router.post("/page-tests", response_model=PageTestOut, status_code=201)
async def create_page_test(body: service.TestIn, s: Write, maker: Maker) -> Any:
    """A test of one live page of the site. 422 ``kpi_required`` without a KPI,
    ``not_a_conversion_kpi`` for one that is not a share of a page's sessions."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, body.site_id)
        row = await service.create(session, s.ctx, site, body)
        return await _out(session, row)


@router.get("/page-tests/{test_id}", response_model=PageTestOut)
async def get_page_test(test_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await _out(session, await service.get(session, s.brand_id, test_id))


@router.post("/page-tests/{test_id}/variants", response_model=PageTestOut, status_code=201)
async def add_page_test_variant(
    test_id: UUID, body: service.VariantIn, s: Write, maker: Maker
) -> Any:
    """Drafts a variant as a new page with the original as its canonical address; review
    and publish it on the Website page as any change."""
    async with tenant_session(s.ctx, maker) as session:
        await service.add_variant(session, s.ctx, s.brand_id, test_id, body)
        return await _out(session, await service.get(session, s.brand_id, test_id))


@router.post("/page-tests/{test_id}/start", response_model=PageTestOut)
async def start_page_test(test_id: UUID, s: Write, maker: Maker) -> Any:
    """409 ``variant_not_live`` until every variant is published, ``variant_not_canonical``
    for a variant whose canonical address is not the original."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.start(session, s.ctx, s.brand_id, test_id)
        return await _out(session, row)


@router.get("/page-tests/{test_id}/results", response_model=ResultsOut)
async def page_test_results(test_id: UUID, s: Numbers, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, test_id)
        read = await service.results(session, row, datetime.now(UTC).date())
        return ResultsOut(
            method=read.method,
            window_start=read.window[0] if read.window else None,
            window_end=read.window[1] if read.window else None,
            required_sessions=read.required_sessions,
            conclusion=read.conclusion,
            reason=read.reason,
            winner_variant_id=read.winner_variant_id,
            account_id=read.account_id,
            pages=[
                PageResultOut(
                    variant_id=p.variant_id,
                    name=p.name,
                    url=p.url,
                    sessions=p.sessions,
                    key_events=p.key_events,
                    rate=p.rate,
                    p_value=p.p_value,
                    adjusted_p_value=p.adjusted_p_value,
                    difference=p.difference,
                )
                for p in read.pages
            ],
        )


@router.post("/page-tests/{test_id}/end", response_model=PageTestOut)
async def end_page_test(test_id: UUID, body: EndIn, s: Execute, maker: Maker) -> Any:
    """Ends a running test: its variants are taken off the site through the gateway. A
    winner is accepted only when the results name it, by a person who did not create the
    test (403 ``creator_cannot_accept``, 409 ``not_the_winner``)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.end(
            session, s.ctx, s.brand_id, test_id, body.accept_variant_id, datetime.now(UTC).date()
        )
        return await _out(session, row)
