"""Measurement storage (backlog 2.6.1-2.6.2, DATABASE_SCHEMA.md §2.7).

- ``data_source``: where numbers come from (a connector account, a manual upload, or the
  simulator). Carries the data realm, so demo numbers can never mix into live ones.
- ``sync_run``: one fetch. The raw payload is kept unchanged in object storage with its
  SHA-256, so every number can be traced back to what the source said.
- ``metric_observation``: append-only facts from a run. A correction is a new row that
  ``supersedes`` the old one; history is never rewritten. ``value_status`` says whether a
  value is present, missing or withheld; missing is never stored as 0.
- ``metric_calculation``: append-only KPI results with the registry version, the inputs
  (observation ids) and the classification (backlog 2.6.4).

Only this module writes these tables (CLAUDE.md constraint 5); the app role may insert and
read observations and calculations but never update or delete them.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

REALMS = ("live", "demo", "test")
SOURCE_KINDS = ("manual", "simulated", "ga4", "search_console", "meta_insights")
SOURCE_STATUSES = ("active", "paused", "error", "revoked")
RUN_STATUSES = ("running", "succeeded", "failed")
VALUE_STATUSES = ("present", "missing", "withheld")
GRAINS = ("day", "week", "month", "quarter", "year", "lifetime")
CALC_STATUSES = ("ok", "unavailable")
CLASSIFICATIONS = ("measured", "calculated", "estimated", "forecast", "proxy", "unavailable")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class DataSource(IdMixin, TimestampMixin, Base):
    __tablename__ = "data_source"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        # Target of the observation FK that pins each observation to its source's realm.
        UniqueConstraint("organization_id", "id", "data_realm", name="uq_data_source_realm"),
        CheckConstraint(_in("kind", SOURCE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", SOURCE_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        # Simulated data is demo data by definition (CLAUDE.md constraint 8).
        CheckConstraint("kind <> 'simulated' OR data_realm = 'demo'", name="simulated_is_demo"),
        CheckConstraint("settlement_days BETWEEN 0 AND 90", name="settlement_range"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    channel: Mapped[str | None] = mapped_column(String(40))
    account_ref: Mapped[str | None] = mapped_column(String(200))
    # Platform key of the connector that fills this source; NULL for upload sources.
    connector: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="active")
    data_realm: Mapped[str] = mapped_column(String(10))
    # Days after a period ends before its numbers are final (KPI_REGISTRY.md §3.4).
    settlement_days: Mapped[int] = mapped_column(Integer, default=0)
    freshness_sla_hours: Mapped[int | None] = mapped_column(Integer)
    # Last successful sync, including a connector sync that found nothing new (freshness).
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a stale alert went out, cleared when that is over: one alert
    # per stale spell (measurement.service.review_freshness).
    stale_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None]


class SyncRun(IdMixin, Base):
    __tablename__ = "sync_run"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("data_source_id", "idempotency_key"),
        CheckConstraint(_in("status", RUN_STATUSES), name="status_valid"),
        CheckConstraint("window_end >= window_start", name="window_order"),
        CheckConstraint(
            "status <> 'succeeded' OR (raw_storage_key IS NOT NULL AND raw_sha256 IS NOT NULL)",
            name="succeeded_has_raw",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    data_source_id: Mapped[UUID]
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    records: Mapped[int] = mapped_column(Integer, default=0)
    raw_storage_key: Mapped[str | None] = mapped_column(String(500))
    raw_sha256: Mapped[str | None] = mapped_column(String(64))
    raw_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(String(500))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by: Mapped[UUID | None]


class MetricObservation(IdMixin, Base):
    __tablename__ = "metric_observation"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "sync_run_id"], ["sync_run.organization_id", "sync_run.id"]
        ),
        # An observation always carries its source's realm, so demo rows can never be
        # labelled live (CLAUDE.md constraint 8). A source's realm cannot change once used.
        ForeignKeyConstraint(
            ["organization_id", "data_source_id", "data_realm"],
            ["data_source.organization_id", "data_source.id", "data_source.data_realm"],
            name="fk_metric_observation_source_realm",
        ),
        ForeignKeyConstraint(
            ["organization_id", "supersedes_id"],
            ["metric_observation.organization_id", "metric_observation.id"],
        ),
        UniqueConstraint("organization_id", "id"),
        # A row can be superseded once; corrections chain.
        UniqueConstraint("supersedes_id"),
        Index(
            "ix_metric_observation_lookup",
            "organization_id",
            "brand_id",
            "data_realm",
            "metric_key",
            "period_start",
        ),
        Index("ix_metric_observation_period_brin", "period_start", postgresql_using="brin"),
        CheckConstraint(_in("value_status", VALUE_STATUSES), name="value_status_valid"),
        CheckConstraint(_in("grain", GRAINS), name="grain_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("period_end >= period_start", name="period_order"),
        CheckConstraint(
            "(value_status = 'present') = (value IS NOT NULL)", name="value_matches_status"
        ),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_format"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    data_source_id: Mapped[UUID]
    sync_run_id: Mapped[UUID]
    metric_key: Mapped[str] = mapped_column(String(64))
    channel: Mapped[str | None] = mapped_column(String(40))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(200))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    grain: Mapped[str] = mapped_column(String(10))
    # Money is integer minor units with ``currency``; other values may be fractional.
    value: Mapped[Decimal | None] = mapped_column(Numeric(30, 6))
    value_status: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str | None] = mapped_column(String(3))
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    data_realm: Mapped[str] = mapped_column(String(10))
    supersedes_id: Mapped[UUID | None]
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MetricCalculation(IdMixin, Base):
    __tablename__ = "metric_calculation"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        Index(
            "ix_metric_calculation_lookup", "organization_id", "brand_id", "kpi_key", "period_start"
        ),
        CheckConstraint(_in("status", CALC_STATUSES), name="status_valid"),
        CheckConstraint(_in("classification", CLASSIFICATIONS), name="classification_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("(status = 'ok') = (value IS NOT NULL)", name="value_matches_status"),
        CheckConstraint(
            "status = 'ok' OR (reason IS NOT NULL AND classification = 'unavailable')",
            name="unavailable_has_reason",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kpi_key: Mapped[str] = mapped_column(String(64))
    kpi_version: Mapped[int] = mapped_column(Integer)
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(15))
    value: Mapped[Decimal | None] = mapped_column(Numeric(30, 6))
    unit: Mapped[str] = mapped_column(String(15))
    currency: Mapped[str | None] = mapped_column(String(3))
    classification: Mapped[str] = mapped_column(String(15))
    reason: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # {"observations": [...ids], "sums": {...}, "context": {...}}
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    provisional: Mapped[bool] = mapped_column(Boolean, default=False)
    data_realm: Mapped[str] = mapped_column(String(10))
    computed_by_type: Mapped[str] = mapped_column(String(20))
    computed_by_id: Mapped[UUID | None]
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
