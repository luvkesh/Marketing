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
- ``search_term``: a brand's search terms (backlog 3.1.6). A Search Console query containing
  one, as whole words, is branded. Removing a term archives it.
- ``search_query_report``: append-only per-query totals over a period, computed from the
  Search Console query observations with the terms of the moment (backlog 3.1.6); research
  cites one as a source.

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
    ColumnElement,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    exists,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, aliased, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

REALMS = ("live", "demo", "test")
SOURCE_KINDS = (
    "manual",
    "simulated",
    "ga4",
    "search_console",
    "meta_insights",
    "email_provider",
    # The brand's own orders, read daily for Results (mos.measurement.orders).
    "first_party_orders",
    # Lead Hunter's daily funnel counts (mos.measurement.lead_readings).
    "first_party_leads",
)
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
        # One orders source per brand and realm (migration 0425).
        Index(
            "uq_data_source_orders_per_brand",
            "organization_id",
            "brand_id",
            "data_realm",
            unique=True,
            postgresql_where=text("kind = 'first_party_orders'"),
        ),
        # One Lead Hunter source per brand and realm (migration 0453).
        Index(
            "uq_data_source_leads_per_brand",
            "organization_id",
            "brand_id",
            "data_realm",
            unique=True,
            postgresql_where=text("kind = 'first_party_leads'"),
        ),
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
        # Partitioned by month of period_start (migration 0148), so every key carries it. A
        # correction keeps the period it corrects, so it refers to (id, period_start).
        ForeignKeyConstraint(
            ["organization_id", "supersedes_id", "period_start"],
            [
                "metric_observation.organization_id",
                "metric_observation.id",
                "metric_observation.period_start",
            ],
            name="fk_metric_observation_supersedes",
        ),
        UniqueConstraint("organization_id", "id", "period_start"),
        # A row can be superseded once; corrections chain.
        UniqueConstraint("supersedes_id", "period_start"),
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


def not_superseded(first: date | None = None, last: date | None = None) -> ColumnElement[bool]:
    """SQL for "no newer version of this observation exists". A correction keeps the period
    it corrects (``fk_metric_observation_supersedes``), so the probe also matches
    ``period_start``; with the window's first and last day it reads only those months'
    partitions instead of every observation of the organization."""
    newer = aliased(MetricObservation)
    probe: list[ColumnElement[bool]] = [
        newer.supersedes_id == MetricObservation.id,
        newer.period_start == MetricObservation.period_start,
    ]
    if first is not None:
        probe.append(newer.period_start >= first)
    if last is not None:
        probe.append(newer.period_start <= last)
    return ~exists().where(*probe)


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


class SearchTerm(IdMixin, Base):
    __tablename__ = "search_term"
    __table_args__ = (
        brand_fk(),
        CheckConstraint("char_length(term) BETWEEN 2 AND 100", name="term_length"),
        CheckConstraint("(archived_at IS NULL) = (archived_by IS NULL)", name="archived_has_who"),
        # One active rule per term and brand; an archived term may be added again.
        Index(
            "uq_search_term_active",
            "brand_id",
            "term",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # Case-folded, with single spaces (search_queries.normalize).
    term: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class SearchQueryReport(IdMixin, Base):
    __tablename__ = "search_query_report"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"], ["data_source.organization_id", "data_source.id"]
        ),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("period_end >= period_start", name="period_order"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="hash_hex"),
        Index("ix_search_query_report_brand", "brand_id", "computed_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    # One source when several report the same queries; otherwise every source of the realm.
    data_source_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    # The brand's active terms when it was computed.
    terms: Mapped[list[str]] = mapped_column(JSONB)
    # The top queries: query, clicks, impressions, ctr, position, days, branded.
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # All listed queries, and the branded and non-branded parts (null without terms).
    totals: Mapped[dict[str, Any]] = mapped_column(JSONB)
    days_with_data: Mapped[int] = mapped_column(Integer)
    source_ids: Mapped[list[str]] = mapped_column(JSONB)
    provisional: Mapped[bool] = mapped_column(Boolean)
    notes: Mapped[list[str]] = mapped_column(JSONB)
    # SHA-256 of what the report states (search_queries.content_hash).
    content_hash: Mapped[str] = mapped_column(String(64))
    computed_by_type: Mapped[str] = mapped_column(String(20))
    computed_by_id: Mapped[UUID | None]
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


ANOMALY_STATUSES = ("new", "acknowledged", "dismissed")
ANOMALY_DIRECTIONS = ("up", "down")


class MetricAnomaly(IdMixin, TimestampMixin, Base):
    """One unusual day of a brand's daily KPI series per channel (backlog 8.3.1), found by a
    versioned method (``robust_z@1``). At most one per series and day; a person acknowledges
    or dismisses it. Observational: it says what was seen, never why."""

    __tablename__ = "metric_anomaly"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint(
            "organization_id",
            "brand_id",
            "channel",
            "kpi_key",
            "kpi_version",
            "data_realm",
            "day",
            name="uq_metric_anomaly_series_day",
        ),
        CheckConstraint(_in("status", ANOMALY_STATUSES), name="status_valid"),
        CheckConstraint(_in("direction", ANOMALY_DIRECTIONS), name="direction_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("classification", CLASSIFICATIONS), name="classification_valid"),
        CheckConstraint("expected_low <= expected_high", name="expected_range_order"),
        CheckConstraint(
            "(status = 'new') = (acted_by IS NULL) AND (acted_by IS NULL) = (acted_at IS NULL)",
            name="acted_complete",
        ),
        Index("ix_metric_anomaly_brand_day", "organization_id", "brand_id", "day"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    kpi_key: Mapped[str] = mapped_column(String(64))
    kpi_version: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    unit: Mapped[str] = mapped_column(String(15))
    currency: Mapped[str | None] = mapped_column(String(3))
    # The day's value classification (measured, calculated, proxy) from the engine.
    classification: Mapped[str] = mapped_column(String(15))
    expected_low: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    expected_high: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    score: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    direction: Mapped[str] = mapped_column(String(4))
    method: Mapped[str] = mapped_column(String(30))
    # What the score was computed from, so it can be recomputed: the mode (weekday or
    # trailing), the baseline days and values, median, spread and threshold.
    baseline: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    sync_run_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(15), default="new")
    acted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(500))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CreativeFatigue(IdMixin, TimestampMixin, Base):
    """A post whose click-through or engagement rate fell while its frequency rose (backlog
    8.3.2), judged by ``fatigue@1`` over its daily lifetime snapshots. One per post, rate
    KPI and method; a person acknowledges or dismisses it. Observational."""

    __tablename__ = "creative_fatigue"
    __table_args__ = (
        brand_fk(),
        # Carries its source's realm, so a demo note can never be labelled live.
        ForeignKeyConstraint(
            ["organization_id", "data_source_id", "data_realm"],
            ["data_source.organization_id", "data_source.id", "data_source.data_realm"],
            name="fk_creative_fatigue_source_realm",
        ),
        UniqueConstraint(
            "organization_id",
            "data_source_id",
            "entity_type",
            "entity_id",
            "kpi_key",
            "kpi_version",
            "method",
            name="uq_creative_fatigue_entity_kpi",
        ),
        CheckConstraint(_in("status", ANOMALY_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("first_day < last_day", name="day_order"),
        CheckConstraint("days_used >= 7", name="enough_days"),
        CheckConstraint(
            "(status = 'new') = (acted_by IS NULL) AND (acted_by IS NULL) = (acted_at IS NULL)",
            name="acted_complete",
        ),
        Index("ix_creative_fatigue_brand_day", "organization_id", "brand_id", "last_day"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    data_source_id: Mapped[UUID]
    channel: Mapped[str | None] = mapped_column(String(40))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(200))
    kpi_key: Mapped[str] = mapped_column(String(64))
    kpi_version: Mapped[int] = mapped_column(Integer)
    first_day: Mapped[date] = mapped_column(Date)
    last_day: Mapped[date] = mapped_column(Date)
    days_used: Mapped[int] = mapped_column(Integer)
    # The rate fitted by Theil-Sen at the first and last day judged, the frequency as
    # computed on those days; slopes per day; Mann-Kendall two-sided p-values.
    rate_start: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    rate_end: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    rate_slope: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    rate_p_value: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    frequency_start: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    frequency_end: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    frequency_slope: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    frequency_p_value: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    method: Mapped[str] = mapped_column(String(30))
    # The days, daily rates and frequencies it was judged on, and the observation ids.
    series: Mapped[dict[str, Any]] = mapped_column(JSONB)
    summary: Mapped[str] = mapped_column(String(500))
    data_realm: Mapped[str] = mapped_column(String(10))
    sync_run_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(15), default="new")
    acted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(500))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
