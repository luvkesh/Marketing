"""Saved reports (backlog 9.3.1): definitions, and running them through ``measurement``.

A report holds no numbers. Running one calls the measurement service for every KPI and
channel it names (``kpi_total`` for the whole range, ``kpi_series`` per calendar bucket),
so every value is the engine's ``MetricValue`` with its classification, and a value the
data cannot support is unavailable with the reason, never zero. The data realm is the
report's own: a live report reads only live observations, a demo report only demo ones.
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement import service as measurement
from mos.measurement.registry import registry
from mos.measurement.series import Granularity, TooManyPointsError, buckets
from mos.measurement.values import MetricValue
from mos.plans import features
from mos.reports.models import SavedReport
from mos.tenancy.models import Brand

MAX_KPIS = 20
MAX_CHANNELS = 10
MAX_FIXED_DAYS = 731
# KPIs x channels x points in one run, so one report cannot ask for an unbounded result.
MAX_CELLS = 2_000
FIELDS = (
    "brand_id",
    "name",
    "kpis",
    "channels",
    "granularity",
    "range_kind",
    "period_start",
    "period_end",
    "rolling_days",
    "data_realm",
    "context",
)


def today_utc() -> date:
    return datetime.now(UTC).date()


def resolve_range(report: SavedReport, today: date) -> tuple[date, date]:
    """The report's dates: as saved when fixed; the last N whole days ending yesterday
    (UTC) when rolling."""
    if report.range_kind == "fixed":
        if report.period_start is None or report.period_end is None:
            raise ValueError("a fixed range has both dates (ck_saved_report_range_valid)")
        return report.period_start, report.period_end
    if report.rolling_days is None:
        raise ValueError("a rolling range has its days (ck_saved_report_range_valid)")
    end = today - timedelta(days=1)
    return end - timedelta(days=report.rolling_days - 1), end


def _points(granularity: str, start: date, end: date) -> int:
    if granularity == "total":
        return 1
    try:
        return len(buckets(cast(Granularity, granularity), start, end))
    except TooManyPointsError as exc:
        raise ProblemError(422, "too_many_points", str(exc)) from exc


def _check(report: SavedReport, today: date) -> None:
    """Every KPI is a registry version, required context is given, and the size is bounded."""
    seen: set[tuple[str, int]] = set()
    for item in report.kpis:
        ref = (item["key"], item["version"])
        kpi = registry().get(*ref)
        if kpi is None:
            raise ProblemError(422, "unknown_kpi", f"{ref[0]}@{ref[1]} is not in the KPI registry")
        if ref in seen:
            raise ProblemError(422, "duplicate_kpi", f"{kpi.ref} is chosen twice")
        seen.add(ref)
        missing = [c for c in kpi.requires_context if not report.context.get(c)]
        if missing:
            raise ProblemError(
                422, "context_required", f"{kpi.ref} needs context: {', '.join(missing)}"
            )
    if len(set(report.channels)) != len(report.channels):
        raise ProblemError(422, "duplicate_channel", "a channel is chosen twice")
    start, end = resolve_range(report, today)
    if report.range_kind == "fixed" and (end - start).days + 1 > MAX_FIXED_DAYS:
        raise ProblemError(422, "period_too_long", f"at most {MAX_FIXED_DAYS} days")
    cells = (
        len(report.kpis) * max(1, len(report.channels)) * _points(report.granularity, start, end)
    )
    if cells > MAX_CELLS:
        raise ProblemError(
            422,
            "report_too_large",
            f"{cells} values; at most {MAX_CELLS} (fewer KPIs, channels or a coarser grain)",
        )


async def _brand(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> None:
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise not_found("brand")
    if await session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
        raise not_found("brand")


def _visible(ctx: OrgContext, report: SavedReport) -> bool:
    return report.brand_id is None or ctx.brand_ids is None or report.brand_id in ctx.brand_ids


async def list_reports(session: AsyncSession, ctx: OrgContext) -> list[SavedReport]:
    rows = await session.scalars(
        select(SavedReport).order_by(SavedReport.created_at, SavedReport.id)
    )
    return [r for r in rows if _visible(ctx, r)]


async def get_report(session: AsyncSession, ctx: OrgContext, report_id: UUID) -> SavedReport:
    report = await session.get(SavedReport, report_id)
    if report is None or not _visible(ctx, report):
        raise not_found("report")
    return report


def _summary(report: SavedReport) -> dict[str, Any]:
    return {
        "name": report.name,
        "brand_id": str(report.brand_id) if report.brand_id else None,
        "kpis": [f"{k['key']}@{k['version']}" for k in report.kpis],
        "channels": list(report.channels),
        "granularity": report.granularity,
        "range": report.range_kind,
        "realm": report.data_realm,
    }


async def create_report(
    session: AsyncSession, ctx: OrgContext, fields: dict[str, Any], today: date | None = None
) -> SavedReport:
    await features.require(session, ctx.org_id, "team_tools")
    if fields.get("brand_id") is not None:
        await _brand(session, ctx, fields["brand_id"])
    report = SavedReport(
        organization_id=ctx.org_id,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
        **{k: fields[k] for k in FIELDS},
    )
    _check(report, today or today_utc())
    session.add(report)
    await session.flush()
    await audit.record(session, ctx, "report.created", "saved_report", report.id, _summary(report))
    return report


async def update_report(
    session: AsyncSession,
    ctx: OrgContext,
    report_id: UUID,
    fields: dict[str, Any],
    today: date | None = None,
) -> SavedReport:
    report = await get_report(session, ctx, report_id)
    if fields.get("brand_id") is not None and fields["brand_id"] != report.brand_id:
        await _brand(session, ctx, fields["brand_id"])
    before = _summary(report)
    for k in FIELDS:
        setattr(report, k, fields[k])
    _check(report, today or today_utc())
    report.updated_by = ctx.user_id
    report.updated_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "report.updated",
        "saved_report",
        report.id,
        {"before": before, "after": _summary(report)},
    )
    return report


async def delete_report(session: AsyncSession, ctx: OrgContext, report_id: UUID) -> None:
    """A definition only: deleting it removes no number (measurement keeps everything)."""
    report = await get_report(session, ctx, report_id)
    summary = _summary(report)
    await session.delete(report)
    await session.flush()
    await audit.record(session, ctx, "report.deleted", "saved_report", report_id, summary)


# --- running -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Point:
    period_start: date
    period_end: date
    value: MetricValue
    days_with_data: int


@dataclass(frozen=True)
class Result:
    kpi: str
    version: int
    name: str
    unit: str
    channel: str | None
    points: list[Point]
    source_ids: list[UUID]
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Run:
    report: SavedReport
    brand_id: UUID
    period_start: date
    period_end: date
    generated_at: datetime
    results: list[Result]


async def run_report(
    session: AsyncSession,
    ctx: OrgContext,
    report_id: UUID,
    brand_id: UUID | None = None,
    today: date | None = None,
) -> Run:
    """Every KPI for every channel through the measurement service. A read: nothing is
    stored or audited. A report without a brand is run for the brand given."""
    report = await get_report(session, ctx, report_id)
    if report.brand_id is not None:
        if brand_id is not None and brand_id != report.brand_id:
            raise ProblemError(422, "brand_mismatch", "this report belongs to another brand")
        brand_id = report.brand_id
    elif brand_id is None:
        raise ProblemError(422, "brand_required", "this report has no brand; pass brand_id")
    else:
        await _brand(session, ctx, brand_id)
    day = today or today_utc()
    start, end = resolve_range(report, day)
    channels: list[str | None] = list(report.channels) or [None]
    results: list[Result] = []
    for item in report.kpis:
        kpi = registry().get(item["key"], item["version"])
        if kpi is None:  # a published version never disappears (registry lock test)
            raise ProblemError(409, "unknown_kpi", f"{item['key']}@{item['version']} is gone")
        for channel in channels:
            common: dict[str, Any] = {
                "kpi_key": kpi.key,
                "kpi_version": kpi.version,
                "period_start": start,
                "period_end": end,
                "channel": channel,
                "realm": report.data_realm,
                "context": dict(report.context),
                "today": day,
            }
            if report.granularity == "total":
                total = await measurement.kpi_total(session, brand_id, **common)
                points = [Point(start, end, total.value, total.days_with_data)]
                sources, notes = total.source_ids, []
            else:
                series = await measurement.kpi_series(
                    session, brand_id, granularity=cast(Granularity, report.granularity), **common
                )
                points = [
                    Point(p.period_start, p.period_end, p.value, p.days_with_data)
                    for p in series.points
                ]
                sources, notes = series.source_ids, series.notes
            results.append(
                Result(kpi.key, kpi.version, kpi.name, kpi.unit, channel, points, sources, notes)
            )
    return Run(report, brand_id, start, end, datetime.now(UTC), results)


CSV_COLUMNS = (
    "kpi",
    "kpi_version",
    "kpi_name",
    "channel",
    "period_start",
    "period_end",
    "status",
    "value",
    "unit",
    "currency",
    "classification",
    "reason",
    "provisional",
    "data_realm",
    "days",
    "days_with_data",
    "source_ids",
)
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _text(value: str | None) -> str:
    """A text cell a spreadsheet will not run as a formula."""
    if not value:
        return ""
    return f"'{value}" if value.startswith(_FORMULA_START) else value


def to_csv(run: Run) -> str:
    """One row per KPI, channel and period. Every row carries its classification, so a
    number is never exported without it; an unavailable value has no number and a reason."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for r in run.results:
        sources = " ".join(str(s) for s in r.source_ids)
        for p in r.points:
            v = p.value
            writer.writerow(
                (
                    r.kpi,
                    r.version,
                    _text(r.name),
                    _text(r.channel) if r.channel else "all",
                    p.period_start.isoformat(),
                    p.period_end.isoformat(),
                    v.status,
                    v.value if v.value is not None else "",
                    v.unit,
                    v.currency or "",
                    v.classification,
                    _text(v.reason),
                    "true" if v.provisional else "false",
                    v.data_realm or run.report.data_realm,
                    (p.period_end - p.period_start).days + 1,
                    p.days_with_data,
                    sources,
                )
            )
    return out.getvalue()
