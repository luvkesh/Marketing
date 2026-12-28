"""Scheduled tasks, their runs, and the results reports they save (migration 0102).

- ``scheduled_task``: what a person asked for (a kind from the code catalogue with its
  parameters), when (cadence, wall-clock time and time zone) and as whom (``created_by``:
  the run uses that person's permissions at the time it runs). Removed, never deleted.
- ``scheduled_task_run``: one run per task and time it was due (unique), so a run happens
  once however often the runner looks. A finished run never changes (a trigger keeps it so).
- ``results_report``: a saved summary of the brand's KPIs for one whole week or month: the
  ``MetricValue`` envelopes measurement returned, as returned (missing stays unavailable with
  its reason). Append-only.
"""

from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

KINDS = (
    "results_report",
    "trend_check",
    "research_question",
    "weekly_review",
    "ai_search_check",
    "approval_digest",
    "daily_grow",
)
CADENCES = ("daily", "weekly", "monthly")
TASK_STATUSES = ("active", "paused")
RUN_STATUSES = ("pending", "succeeded", "failed", "skipped")
FINISHED = ("succeeded", "failed", "skipped")
TRIGGERS = ("schedule", "manual")
REPORT_PERIODS = ("week", "month")
REALMS = ("live", "demo", "test")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ScheduledTask(IdMixin, TimestampMixin, Base):
    __tablename__ = "scheduled_task"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("cadence", CADENCES), name="cadence_valid"),
        CheckConstraint(_in("status", TASK_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "(cadence = 'weekly') = (weekday IS NOT NULL) "
            "AND (weekday IS NULL OR weekday BETWEEN 1 AND 7)",
            name="weekday_valid",
        ),
        CheckConstraint(
            "(cadence = 'monthly') = (day_of_month IS NOT NULL) "
            "AND (day_of_month IS NULL OR day_of_month BETWEEN 1 AND 28)",
            name="day_of_month_valid",
        ),
        CheckConstraint(
            "(status = 'paused') = (paused_reason IS NOT NULL AND paused_at IS NOT NULL)",
            name="paused_why",
        ),
        CheckConstraint("(removed_at IS NULL) = (removed_by IS NULL)", name="removed_has_person"),
        Index("ix_scheduled_task_brand", "brand_id", "created_at"),
        # The runner's question: which active tasks are due.
        Index(
            "ix_scheduled_task_due",
            "next_run_at",
            postgresql_where=text("status = 'active' AND removed_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(40))
    # Validated by the kind's parameter model (mos.scheduled_tasks.kinds).
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    title: Mapped[str] = mapped_column(String(200))
    cadence: Mapped[str] = mapped_column(String(10))
    # Wall-clock time in ``timezone`` (IANA name).
    time_of_day: Mapped[time] = mapped_column(Time)
    timezone: Mapped[str] = mapped_column(String(64))
    # ISO weekday: 1 = Monday ... 7 = Sunday.
    weekday: Mapped[int | None] = mapped_column(SmallInteger)
    day_of_month: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10), default="active")
    paused_reason: Mapped[str | None] = mapped_column(String(300))
    # NULL when the runner paused it (the person it runs as lost access).
    paused_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class ScheduledTaskRun(IdMixin, Base):
    __tablename__ = "scheduled_task_run"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "task_id"],
            ["scheduled_task.organization_id", "scheduled_task.brand_id", "scheduled_task.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "brand_id", "id"),
        # Idempotency (CLAUDE.md 10): one run per task and due time.
        UniqueConstraint("task_id", "scheduled_for"),
        CheckConstraint(_in("status", RUN_STATUSES), name="status_valid"),
        CheckConstraint(_in("trigger", TRIGGERS), name="trigger_valid"),
        CheckConstraint("(status = 'pending') = (finished_at IS NULL)", name="finished_when"),
        CheckConstraint("status <> 'succeeded' OR result IS NOT NULL", name="succeeded_says_what"),
        CheckConstraint(
            "status NOT IN ('failed', 'skipped') "
            "OR (reason IS NOT NULL AND reason_code IS NOT NULL)",
            name="not_run_says_why",
        ),
        CheckConstraint(
            "(result_ref_type IS NULL) = (result_ref_id IS NULL)", name="result_ref_whole"
        ),
        Index("ix_scheduled_task_run_task", "task_id", "scheduled_for"),
        Index(
            "ix_scheduled_task_run_pending",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    task_id: Mapped[UUID]
    trigger: Mapped[str] = mapped_column(String(10))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The person the run acts as (the task's creator).
    as_user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What it did, in a plain sentence.
    result: Mapped[str | None] = mapped_column(String(500))
    # What it made: a results report, a research question...
    result_ref_type: Mapped[str | None] = mapped_column(String(40))
    result_ref_id: Mapped[UUID | None]
    # Ids and counts behind the sentence (no numbers of the brand's own).
    result_data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Why it was skipped or failed: a code and a plain sentence.
    reason_code: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResultsReport(IdMixin, Base):
    __tablename__ = "results_report"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "task_id"],
            ["scheduled_task.organization_id", "scheduled_task.brand_id", "scheduled_task.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "run_id"],
            [
                "scheduled_task_run.organization_id",
                "scheduled_task_run.brand_id",
                "scheduled_task_run.id",
            ],
            ondelete="CASCADE",
        ),
        # A run saves at most one report.
        UniqueConstraint("run_id"),
        CheckConstraint(_in("period", REPORT_PERIODS), name="period_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("period_end >= period_start", name="period_order"),
        Index("ix_results_report_brand", "brand_id", "period_end"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    task_id: Mapped[UUID]
    run_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    period: Mapped[str] = mapped_column(String(10))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    # The zone the period's days were counted in.
    timezone: Mapped[str] = mapped_column(String(64))
    kpi_keys: Mapped[list[str]] = mapped_column(JSONB)
    # One MetricValue envelope per KPI, in kpi_keys order, as measurement returned it.
    kpi_values: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Any value the source may still revise.
    provisional: Mapped[bool] = mapped_column(Boolean)
    summary: Mapped[str] = mapped_column(String(500))
    data_realm: Mapped[str] = mapped_column(String(10))
    # The person the run acted as.
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
