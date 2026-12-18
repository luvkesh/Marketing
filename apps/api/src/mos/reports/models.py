"""Saved report definitions (backlog 9.3.1, DATABASE_SCHEMA.md).

A ``saved_report`` stores only what to compute: registry KPIs pinned to a version, the
channels to break down by, a granularity, a fixed or rolling date range and the data
realm. It stores no numbers: running it asks ``measurement`` each time.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin

GRANULARITIES = ("total", "day", "week", "month")
RANGE_KINDS = ("fixed", "rolling")
REALMS = ("live", "demo", "test")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SavedReport(IdMixin, Base):
    __tablename__ = "saved_report"
    __table_args__ = (
        # A brand's report goes with its brand; a report without a brand is run for any
        # brand the person can read.
        ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("granularity", GRANULARITIES), name="granularity_valid"),
        CheckConstraint(_in("range_kind", RANGE_KINDS), name="range_kind_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="data_realm_valid"),
        CheckConstraint(
            "(range_kind = 'fixed' AND period_start IS NOT NULL AND period_end IS NOT NULL"
            " AND period_end >= period_start AND rolling_days IS NULL)"
            " OR (range_kind = 'rolling' AND rolling_days BETWEEN 1 AND 366"
            " AND period_start IS NULL AND period_end IS NULL)",
            name="range_valid",
        ),
        CheckConstraint(
            "jsonb_typeof(kpis) = 'array' AND jsonb_array_length(kpis) >= 1", name="kpis_list"
        ),
        CheckConstraint("jsonb_typeof(channels) = 'array'", name="channels_list"),
        CheckConstraint("jsonb_typeof(context) = 'object'", name="context_object"),
        Index("ix_saved_report_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(200))
    # [{"key": ..., "version": ...}], each a registry KPI version.
    kpis: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Channel labels to break down by; empty means all channels together.
    channels: Mapped[list[str]] = mapped_column(JSONB)
    granularity: Mapped[str] = mapped_column(String(10))
    range_kind: Mapped[str] = mapped_column(String(10))
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    # The last N whole days, ending yesterday (UTC).
    rolling_days: Mapped[int | None] = mapped_column(Integer)
    data_realm: Mapped[str] = mapped_column(String(10))
    # KPI context such as ``attribution_model``, passed to the engine as given.
    context: Mapped[dict[str, str]] = mapped_column(JSONB)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[UUID | None]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
