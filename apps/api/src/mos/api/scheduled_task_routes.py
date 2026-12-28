"""Scheduled tasks and the results reports they save (``mos.scheduled_tasks``). Reading tasks
needs ``brand.read``; making, changing, pausing, resuming, removing or running one needs the
permission of its kind (the one its manual route needs), checked by the service. Reports
hold KPI numbers, so reading them needs ``analytics.read``, as measurement does."""

from datetime import date, datetime, time
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.measurement.values import MetricValue
from mos.scheduled_tasks import api as scheduled
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["scheduled-tasks"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Analytics = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]

KindKey = Literal[
    "results_report",
    "trend_check",
    "research_question",
    "weekly_review",
    "ai_search_check",
    "approval_digest",
    "daily_grow",
]
Cadence = Literal["daily", "weekly", "monthly"]
TaskStatus = Literal["active", "paused"]
Realm = Literal["live", "demo", "test"]


class ScheduledTaskKindOut(BaseModel):
    key: KindKey
    name: str
    description: str
    permission: str = Field(description="Needed to set one up, and by the person it runs as.")
    department: str = Field(description="A pause of this department stops its runs.")
    params_schema: dict[str, Any]
    can_manage: bool = Field(description="Whether the caller may set one up for this brand.")
    available: bool = Field(description="Whether this deployment can do it at all.")
    one_each: bool = Field(description="One per person and brand.")


class ScheduledTaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: KindKey
    params: dict[str, Any] = Field(
        default_factory=dict, description="As the kind's params_schema describes."
    )
    cadence: Cadence
    time_of_day: time = Field(description="Wall-clock time in the time zone, e.g. 09:00.")
    timezone: str | None = Field(
        default=None, max_length=64, description="IANA name; default: the brand's time zone."
    )
    weekday: int | None = Field(
        default=None, ge=1, le=7, description="Weekly only: 1 = Monday ... 7 = Sunday."
    )
    day_of_month: int | None = Field(default=None, ge=1, le=28, description="Monthly only.")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    realm: Realm | None = Field(
        default=None, description="Default: the organization's. Demo never mixes with live."
    )


class ScheduledTaskUpdateIn(BaseModel):
    """A task's new schedule, and optionally new parameters and name. Its kind, the person
    it runs as and its data realm do not change."""

    model_config = ConfigDict(extra="forbid")
    params: dict[str, Any] | None = Field(
        default=None, description="As the kind's params_schema describes; None keeps them."
    )
    cadence: Cadence
    time_of_day: time = Field(description="Wall-clock time in the time zone, e.g. 09:00.")
    timezone: str | None = Field(
        default=None, max_length=64, description="IANA name; default: the brand's time zone."
    )
    weekday: int | None = Field(
        default=None, ge=1, le=7, description="Weekly only: 1 = Monday ... 7 = Sunday."
    )
    day_of_month: int | None = Field(default=None, ge=1, le=28, description="Monthly only.")
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="None keeps a name a person gave; a name the app made follows the task.",
    )


class ScheduledTaskPauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=300)


class ScheduledTaskOut(BaseModel):
    id: UUID
    kind: KindKey
    kind_name: str
    title: str
    params: dict[str, Any]
    cadence: Cadence
    time_of_day: time
    timezone: str
    weekday: int | None
    day_of_month: int | None
    schedule: str = Field(description="When it runs, in words.")
    status: TaskStatus
    paused_reason: str | None
    paused_by: UUID | None = Field(description="None when the runner paused it.")
    paused_at: datetime | None
    next_run_at: datetime = Field(description="While paused: when it was next due.")
    last_run_at: datetime | None
    data_realm: str
    created_by: UUID = Field(description="The person it runs as, with their permissions then.")
    created_at: datetime
    removed_at: datetime | None
    permission: str
    can_manage: bool = Field(
        description="Whether the caller may pause, resume, run or remove it: the kind's "
        "permission, and for a results report or weekly review someone else set up, "
        "`reports.write` too."
    )


class ScheduledTaskRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    task_id: UUID
    trigger: Literal["schedule", "manual"]
    scheduled_for: datetime
    as_user_id: UUID
    status: Literal["pending", "succeeded", "failed", "skipped"]
    started_at: datetime | None
    finished_at: datetime | None
    result: str | None = Field(description="What it did, in a plain sentence.")
    result_ref_type: str | None = Field(description="What it made: results_report, ...")
    result_ref_id: UUID | None
    result_data: dict[str, Any]
    reason_code: str | None
    reason: str | None = Field(description="Why it was skipped or failed.")


class ScheduledTaskDetailOut(ScheduledTaskOut):
    runs: list[ScheduledTaskRunOut] = Field(description="The most recent runs, newest first.")


class ResultsReportOut(BaseModel):
    id: UUID
    task_id: UUID
    run_id: UUID
    title: str
    period: Literal["week", "month"]
    period_start: date
    period_end: date
    timezone: str
    kpis: list[MetricValue] = Field(
        description="Each KPI as measurement computed it; unavailable values keep the reason."
    )
    provisional: bool = Field(description="A source may still revise some of these numbers.")
    summary: str
    data_realm: str = Field(description="Demo reports are badged and never mix with live.")
    created_by: UUID
    created_at: datetime


def task_out(task: scheduled.ScheduledTask, s: BrandScope) -> ScheduledTaskOut:
    kind = scheduled.kind_of(task.kind)
    return ScheduledTaskOut.model_validate(
        {
            **{k: getattr(task, k) for k in ScheduledTaskOut.model_fields if hasattr(task, k)},
            "kind_name": kind.name,
            "schedule": scheduled.schedule_text(task),
            "permission": kind.permission,
            "can_manage": scheduled.can_manage_task(s.ctx, task, kind),
        }
    )


def report_out(report: scheduled.ResultsReport) -> ResultsReportOut:
    return ResultsReportOut.model_validate(
        {
            **{k: getattr(report, k) for k in ResultsReportOut.model_fields if hasattr(report, k)},
            "kpis": [MetricValue.model_validate(v) for v in report.kpi_values],
        }
    )


@router.get("/scheduled-task-kinds", response_model=list[ScheduledTaskKindOut])
async def list_kinds(s: Read) -> list[ScheduledTaskKindOut]:
    return [
        ScheduledTaskKindOut(
            key=k.key,
            name=k.name,
            description=k.description,
            permission=k.permission,
            department=k.department,
            params_schema=scheduled.params_schema(k),
            can_manage=scheduled.can_manage(s.ctx, s.brand_id, k),
            available=scheduled.kind_available(k),
            one_each=k.one_each,
        )
        for k in scheduled.catalogue()
    ]


@router.get("/scheduled-tasks", response_model=list[ScheduledTaskOut])
async def list_tasks(
    s: Read,
    maker: Maker,
    status: TaskStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=scheduled.MAX_LIST)] = 50,
) -> list[ScheduledTaskOut]:
    """Newest first; removed tasks are left out."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        return [
            task_out(t, s)
            for t in await scheduled.list_tasks(session, s.brand_id, status=status, limit=limit)
        ]


@router.post("/scheduled-tasks", response_model=ScheduledTaskOut, status_code=201)
async def create_task(body: ScheduledTaskIn, s: Read, maker: Maker) -> ScheduledTaskOut:
    """Runs as the caller, who needs the kind's permission (403 otherwise). At most
    ``MAX_ACTIVE`` active tasks per brand (409 ``too_many_tasks``)."""
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.create(
            session,
            s.ctx,
            s.brand_id,
            kind=body.kind,
            params=body.params,
            cadence_name=body.cadence,
            time_of_day=body.time_of_day,
            timezone=body.timezone,
            weekday=body.weekday,
            day_of_month=body.day_of_month,
            title=body.title,
            realm=body.realm,
        )
        await session.refresh(task)
        return task_out(task, s)


@router.get("/scheduled-tasks/{task_id}", response_model=ScheduledTaskDetailOut)
async def get_task(task_id: UUID, s: Read, maker: Maker) -> ScheduledTaskDetailOut:
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.get(session, s.brand_id, task_id)
        runs = await scheduled.runs_of(session, task.id)
        return ScheduledTaskDetailOut(
            **task_out(task, s).model_dump(),
            runs=[ScheduledTaskRunOut.model_validate(r) for r in runs],
        )


@router.get("/scheduled-tasks/{task_id}/runs", response_model=list[ScheduledTaskRunOut])
async def list_runs(
    task_id: UUID,
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=scheduled.MAX_LIST)] = 50,
) -> list[ScheduledTaskRunOut]:
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.get(session, s.brand_id, task_id)
        return [
            ScheduledTaskRunOut.model_validate(r)
            for r in await scheduled.runs_of(session, task.id, limit=limit)
        ]


@router.patch("/scheduled-tasks/{task_id}", response_model=ScheduledTaskOut)
async def update_task(
    task_id: UUID, body: ScheduledTaskUpdateIn, s: Read, maker: Maker
) -> ScheduledTaskOut:
    """Who may pause it may change it (403 otherwise; 409 ``task_removed``). An active task's
    next time is worked out again from now."""
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.update(
            session,
            s.ctx,
            s.brand_id,
            task_id,
            params=body.params,
            cadence_name=body.cadence,
            time_of_day=body.time_of_day,
            timezone=body.timezone,
            weekday=body.weekday,
            day_of_month=body.day_of_month,
            title=body.title,
        )
        await session.refresh(task)
        return task_out(task, s)


@router.post("/scheduled-tasks/{task_id}/pause", response_model=ScheduledTaskOut)
async def pause_task(
    task_id: UUID, body: ScheduledTaskPauseIn, s: Read, maker: Maker
) -> ScheduledTaskOut:
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.pause(session, s.ctx, s.brand_id, task_id, reason=body.reason)
        await session.refresh(task)
        return task_out(task, s)


@router.post("/scheduled-tasks/{task_id}/resume", response_model=ScheduledTaskOut)
async def resume_task(task_id: UUID, s: Read, maker: Maker) -> ScheduledTaskOut:
    """From its next time after now. 409 while the person it runs as cannot do it."""
    async with tenant_session(s.ctx, maker) as session:
        task = await scheduled.resume(session, s.ctx, s.brand_id, task_id)
        await session.refresh(task)
        return task_out(task, s)


@router.delete("/scheduled-tasks/{task_id}", status_code=204)
async def remove_task(task_id: UUID, s: Read, maker: Maker) -> Response:
    """It never runs again; its runs and reports stay."""
    async with tenant_session(s.ctx, maker) as session:
        await scheduled.remove(session, s.ctx, s.brand_id, task_id)
    return Response(status_code=204)


@router.post("/scheduled-tasks/{task_id}/run", response_model=ScheduledTaskRunOut, status_code=201)
async def run_task(task_id: UUID, s: Read, maker: Maker) -> ScheduledTaskRunOut:
    """Runs it once now, as the person it runs as; its next time does not change."""
    async with tenant_session(s.ctx, maker) as session:
        run = await scheduled.run_now(session, s.ctx, s.brand_id, task_id)
        await session.refresh(run)
        return ScheduledTaskRunOut.model_validate(run)


@router.get("/results-reports", response_model=list[ResultsReportOut])
async def list_reports(
    s: Analytics,
    maker: Maker,
    task_id: UUID | None = None,
    realm: Realm | None = None,
    limit: Annotated[int, Query(ge=1, le=scheduled.MAX_LIST)] = 50,
) -> list[ResultsReportOut]:
    """Newest period first."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        found = await scheduled.list_reports(
            session, s.brand_id, task_id=task_id, realm=realm, limit=limit
        )
        return [report_out(r) for r in found]


@router.get("/results-reports/{report_id}", response_model=ResultsReportOut)
async def get_report(report_id: UUID, s: Analytics, maker: Maker) -> ResultsReportOut:
    async with tenant_session(s.ctx, maker) as session:
        return report_out(await scheduled.get_report(session, s.brand_id, report_id))
