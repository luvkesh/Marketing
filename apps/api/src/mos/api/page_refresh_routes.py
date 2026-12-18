"""Page refresh proposals (backlog 6.10.2): the brand's pages that lost search clicks or
position over 28 days, computed in code from its stored Search Console page numbers, with
the before and after numbers they rest on. Reading needs ``knowledge.read``; detecting and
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
from mos.measurement import page_declines
from mos.measurement.values import MetricValue
from mos.research import refreshes
from mos.research.models import PageRefreshSignal
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["research"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("knowledge.write"))]
RefreshStatus = Literal["new", "dismissed", "used"]


class ChangeOut(BaseModel):
    """A change computed in code from the two windows' values."""

    status: Literal["ok", "unavailable"]
    value: Decimal | None
    unit: Literal["ratio", "places"]
    classification: Literal["calculated", "unavailable"]
    reason: str | None = Field(description="Why the change is unavailable.")
    methodology: str


class PageRefreshOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source: Literal["search_console"]
    data_source_id: UUID
    url: str
    clicks_lost: bool
    position_lost: bool
    previous_start: date
    previous_end: date
    current_start: date
    current_end: date
    before: list[MetricValue] = Field(
        description="The page's clicks, impressions, click-through rate and average position "
        "over the previous window, as measurement gave them."
    )
    after: list[MetricValue] = Field(description="The same over the newer window.")
    click_change: ChangeOut = Field(description="(after - before) / before; -0.5 is -50%.")
    position_change: ChangeOut = Field(
        description="After minus before, in places; positive is lower on the page."
    )
    provisional: bool = Field(description="The source may still revise these numbers.")
    methodology: str
    status: RefreshStatus
    status_reason: str | None
    data_realm: str
    computed_at: datetime
    evidence: str = Field(description="The before and after numbers, in words.")


class DetectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    realm: Literal["live", "demo", "test"] = "live"
    data_source_id: UUID | None = Field(default=None, description="Only this source's pages.")


class SourceComparisonOut(BaseModel):
    data_source_id: UUID
    previous_start: date
    previous_end: date
    current_start: date
    current_end: date
    provisional: bool
    considered: int = Field(description="Pages whose clicks are known for both windows.")
    incomplete: int = Field(description="Pages with a day of either window not read yet.")


class DetectOut(BaseModel):
    sources: list[SourceComparisonOut]
    created: list[PageRefreshOut]
    unchanged: int = Field(description="Proposals of these windows already kept.")
    window_days: int
    min_clicks: int
    max_click_change: Decimal
    min_impressions: int
    position_drop: Decimal
    methodology: str
    notes: list[str]


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)


def _change(value: Decimal | None, reason: str | None, unit: str, method: str) -> ChangeOut:
    return ChangeOut.model_validate(
        {
            "status": "ok" if value is not None else "unavailable",
            "value": value,
            "unit": unit,
            "classification": "calculated" if value is not None else "unavailable",
            "reason": reason,
            "methodology": method,
        }
    )


def refresh_out(signal: PageRefreshSignal) -> PageRefreshOut:
    return PageRefreshOut.model_validate(
        {
            **{k: getattr(signal, k) for k in PageRefreshOut.model_fields if hasattr(signal, k)},
            "before": signal.values["before"],
            "after": signal.values["after"],
            "click_change": _change(
                signal.click_change, signal.click_change_reason, "ratio", signal.methodology
            ),
            "position_change": _change(
                signal.position_change, signal.position_change_reason, "places", signal.methodology
            ),
            "evidence": refreshes.sentence(signal),
        }
    )


@router.get("/page-refreshes", response_model=list[PageRefreshOut])
async def list_page_refreshes(
    s: Read,
    maker: Maker,
    status: RefreshStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=refreshes.MAX_LIST)] = 50,
) -> list[PageRefreshOut]:
    """Newest window first, then the pages that lost most clicks."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            refresh_out(r)
            for r in await refreshes.signals(session, s.brand_id, status=status, limit=limit)
        ]


@router.post("/page-refreshes/detect", response_model=DetectOut)
async def detect_page_refreshes(body: DetectIn, s: Write, maker: Maker) -> DetectOut:
    """Compares each Search Console account's newest 28 days of page numbers with the 28
    before (409 ``no_page_data`` without any). Kept once per page and window."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        found = await refreshes.detect(
            session,
            s.ctx,
            s.brand_id,
            today=datetime.now(UTC).date(),
            realm=body.realm,
            data_source_id=body.data_source_id,
        )
        return DetectOut(
            sources=[
                SourceComparisonOut(
                    data_source_id=c.data_source_id,
                    previous_start=c.previous.start,
                    previous_end=c.previous.end,
                    current_start=c.current.start,
                    current_end=c.current.end,
                    provisional=c.provisional,
                    considered=c.considered,
                    incomplete=c.incomplete,
                )
                for c in found.comparisons
            ],
            created=[refresh_out(r) for r in found.created],
            unchanged=found.unchanged,
            window_days=page_declines.WINDOW_DAYS,
            min_clicks=page_declines.MIN_CLICKS,
            max_click_change=page_declines.MAX_CLICK_CHANGE,
            min_impressions=page_declines.MIN_IMPRESSIONS,
            position_drop=page_declines.POSITION_DROP,
            methodology=page_declines.METHODOLOGY,
            notes=[page_declines.STATEMENT],
        )


@router.get("/page-refreshes/{refresh_id}", response_model=PageRefreshOut)
async def get_page_refresh(refresh_id: UUID, s: Read, maker: Maker) -> PageRefreshOut:
    async with tenant_session(s.ctx, maker) as session:
        return refresh_out(await refreshes.get(session, s.brand_id, refresh_id))


@router.post("/page-refreshes/{refresh_id}/dismiss", response_model=PageRefreshOut)
async def dismiss_page_refresh(
    refresh_id: UUID, body: DismissIn, s: Write, maker: Maker
) -> PageRefreshOut:
    async with tenant_session(s.ctx, maker) as session:
        return refresh_out(
            await refreshes.dismiss(session, s.ctx, s.brand_id, refresh_id, body.reason)
        )
