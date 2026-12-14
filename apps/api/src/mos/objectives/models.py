from datetime import date, datetime
from decimal import Decimal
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
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

CATEGORIES = (
    "brand_awareness",
    "brand_perception",
    "engagement",
    "website_traffic",
    "lead_generation",
    "sales",
    "profitability",
    "retention",
    "product_launch",
    "market_expansion",
    "cac_reduction",
    "search_visibility",
    "other",
)


class BusinessObjective(IdMixin, TimestampMixin, Base):
    __tablename__ = "business_objective"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("brand_id", "name"),
        CheckConstraint(f"category IN {CATEGORIES}", name="category"),
        CheckConstraint("priority BETWEEN 1 AND 5", name="priority"),
        CheckConstraint("status IN ('active', 'paused', 'achieved', 'archived')", name="status"),
        CheckConstraint("timeframe_end > timeframe_start", name="timeframe"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(SmallInteger)
    timeframe_start: Mapped[date] = mapped_column(Date)
    timeframe_end: Mapped[date] = mapped_column(Date)
    constraints: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")


class KpiTarget(IdMixin, TimestampMixin, Base):
    """Numbers are ``Numeric`` (exact). Baseline may be unknown: NULL plus a reason, never 0."""

    __tablename__ = "kpi_target"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("objective_id", "kpi_key"),
        CheckConstraint(
            "(baseline_value IS NULL) = (baseline_unavailable_reason IS NOT NULL)",
            name="baseline_or_reason",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    objective_id: Mapped[UUID] = mapped_column(index=True)
    kpi_key: Mapped[str] = mapped_column(String(60))
    kpi_version: Mapped[int] = mapped_column(Integer, default=1)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    baseline_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    baseline_period_start: Mapped[date | None] = mapped_column(Date)
    baseline_period_end: Mapped[date | None] = mapped_column(Date)
    baseline_unavailable_reason: Mapped[str | None] = mapped_column(String(300))
    target_value: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    floor_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    currency: Mapped[str | None] = mapped_column(String(3))


class ObjectiveWeightSet(IdMixin, Base):
    """Immutable, versioned weight sets. Decisions record which version they used."""

    __tablename__ = "objective_weight_set"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("brand_id", "version"),
        Index("uq_weight_set_current", "brand_id", unique=True, postgresql_where="is_current"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    raw_total: Mapped[int] = mapped_column(Integer)
    created_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ObjectiveWeight(IdMixin, Base):
    __tablename__ = "objective_weight"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "weight_set_id"],
            ["objective_weight_set.organization_id", "objective_weight_set.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("weight_set_id", "objective_id"),
        CheckConstraint("raw_weight BETWEEN 0 AND 100", name="raw_range"),
        CheckConstraint(
            "normalized_weight >= 0 AND normalized_weight <= 1", name="normalized_range"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    weight_set_id: Mapped[UUID] = mapped_column(index=True)
    objective_id: Mapped[UUID]
    raw_weight: Mapped[int] = mapped_column(SmallInteger)
    normalized_weight: Mapped[Decimal] = mapped_column(Numeric(9, 8))
