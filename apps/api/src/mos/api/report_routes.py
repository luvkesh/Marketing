"""Saved reports (backlog 9.3.1): definitions, runs and CSV export.

Reading and running a report needs ``analytics.read`` (whoever reads measurement);
saving, changing and deleting one needs ``reports.write`` (analysts and marketers).
"""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mos.api.deps import Maker, require
from mos.core.db import OrgContext, tenant_session
from mos.core.names import VisibleName
from mos.measurement.values import MetricValue
from mos.reports import service
from mos.reports.models import SavedReport

router = APIRouter(prefix="/api/v1/orgs/{org_id}/reports", tags=["reports"])
Read = Annotated[OrgContext, Depends(require("analytics.read"))]
Write = Annotated[OrgContext, Depends(require("reports.write"))]

Label = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_.:-]+$")]
ContextKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]


class KpiRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(ge=1, description="A registry version; the report stays on it.")


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: VisibleName = Field(min_length=1, max_length=200)
    brand_id: UUID | None = Field(
        default=None, description="Without a brand, a run names the brand to read."
    )
    kpis: list[KpiRef] = Field(min_length=1, max_length=service.MAX_KPIS)
    channels: list[Label] = Field(
        default_factory=list,
        max_length=service.MAX_CHANNELS,
        description="One result per channel; empty means all channels together.",
    )
    granularity: Literal["total", "day", "week", "month"] = Field(
        default="total",
        description="total: one value over the range; otherwise whole calendar buckets.",
    )
    range_kind: Literal["fixed", "rolling"]
    period_start: date | None = None
    period_end: date | None = None
    rolling_days: int | None = Field(
        default=None, ge=1, le=366, description="The last N whole days, ending yesterday (UTC)."
    )
    data_realm: Literal["live", "demo", "test"] = Field(
        default="live", description="Demo and live data are never combined."
    )
    context: dict[ContextKey, Annotated[str, Field(min_length=1, max_length=60)]] = Field(
        default_factory=dict, max_length=10
    )

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.range_kind == "fixed":
            if self.period_start is None or self.period_end is None:
                raise ValueError("a fixed range needs period_start and period_end")
            if self.period_end < self.period_start:
                raise ValueError("period_end is before period_start")
            if self.rolling_days is not None:
                raise ValueError("rolling_days is for a rolling range")
        else:
            if self.rolling_days is None:
                raise ValueError("a rolling range needs rolling_days")
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a rolling range has no period_start or period_end")
        return self


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    brand_id: UUID | None
    name: str
    kpis: list[KpiRef]
    channels: list[str]
    granularity: str
    range_kind: str
    period_start: date | None
    period_end: date | None
    rolling_days: int | None
    data_realm: str
    context: dict[str, str]
    created_by: UUID | None
    created_at: datetime
    updated_by: UUID | None
    updated_at: datetime


class ReportPointOut(BaseModel):
    period_start: date
    period_end: date
    value: MetricValue
    days: int = Field(description="Days in the period.")
    days_with_data: int = Field(description="Days the data used covers.")


class ReportResultOut(BaseModel):
    kpi: str
    version: int
    name: str
    unit: str
    channel: str | None = Field(description="Null: all channels together.")
    points: list[ReportPointOut]
    source_ids: list[UUID] = Field(description="Sources whose observations the values used.")
    notes: list[str]


class ReportRunOut(BaseModel):
    """Computed now by ``measurement``; nothing is stored."""

    report_id: UUID
    name: str
    brand_id: UUID
    data_realm: str
    granularity: str
    period_start: date
    period_end: date
    generated_at: datetime
    results: list[ReportResultOut]


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: UUID | None = Field(
        default=None, description="Required for a report without a brand."
    )


def _fields(body: ReportIn) -> dict[str, Any]:
    fields = body.model_dump()
    fields["kpis"] = [k.model_dump() for k in body.kpis]
    return fields


def _run_out(run: service.Run) -> ReportRunOut:
    return ReportRunOut(
        report_id=run.report.id,
        name=run.report.name,
        brand_id=run.brand_id,
        data_realm=run.report.data_realm,
        granularity=run.report.granularity,
        period_start=run.period_start,
        period_end=run.period_end,
        generated_at=run.generated_at,
        results=[
            ReportResultOut(
                kpi=r.kpi,
                version=r.version,
                name=r.name,
                unit=r.unit,
                channel=r.channel,
                points=[
                    ReportPointOut(
                        period_start=p.period_start,
                        period_end=p.period_end,
                        value=p.value,
                        days=(p.period_end - p.period_start).days + 1,
                        days_with_data=p.days_with_data,
                    )
                    for p in r.points
                ],
                source_ids=r.source_ids,
                notes=r.notes,
            )
            for r in run.results
        ],
    )


@router.get("", response_model=list[ReportOut])
async def list_reports(ctx: Read, maker: Maker) -> list[SavedReport]:
    async with tenant_session(ctx, maker) as session:
        return await service.list_reports(session, ctx)


@router.post("", response_model=ReportOut, status_code=201)
async def create_report(body: ReportIn, ctx: Write, maker: Maker) -> SavedReport:
    async with tenant_session(ctx, maker) as session:
        return await service.create_report(session, ctx, _fields(body))


@router.get("/{report_id}", response_model=ReportOut)
async def get_report(report_id: UUID, ctx: Read, maker: Maker) -> SavedReport:
    async with tenant_session(ctx, maker) as session:
        return await service.get_report(session, ctx, report_id)


@router.put("/{report_id}", response_model=ReportOut)
async def update_report(report_id: UUID, body: ReportIn, ctx: Write, maker: Maker) -> SavedReport:
    async with tenant_session(ctx, maker) as session:
        return await service.update_report(session, ctx, report_id, _fields(body))


@router.delete("/{report_id}", status_code=204)
async def delete_report(report_id: UUID, ctx: Write, maker: Maker) -> Response:
    async with tenant_session(ctx, maker) as session:
        await service.delete_report(session, ctx, report_id)
    return Response(status_code=204)


@router.post("/{report_id}/run", response_model=ReportRunOut)
async def run_report(report_id: UUID, body: RunIn, ctx: Read, maker: Maker) -> ReportRunOut:
    """Every KPI for every channel over the report's dates, each a ``MetricValue`` with
    its classification; missing data is unavailable with the reason, never zero."""
    async with tenant_session(ctx, maker) as session:
        run = await service.run_report(session, ctx, report_id, body.brand_id)
    return _run_out(run)


@router.get(
    "/{report_id}/export.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "The run as CSV."}},
)
async def export_csv(
    report_id: UUID, ctx: Read, maker: Maker, brand_id: UUID | None = None
) -> Response:
    """The run as CSV, one row per KPI, channel and period, with a classification column
    on every row."""
    async with tenant_session(ctx, maker) as session:
        run = await service.run_report(session, ctx, report_id, brand_id)
    slug = re.sub(r"[^a-z0-9]+", "-", run.report.name.lower()).strip("-")[:60] or "report"
    filename = f"{slug}-{run.period_start}-{run.period_end}.csv"
    return Response(
        content=service.to_csv(run),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
