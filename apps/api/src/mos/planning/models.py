"""Marketing strategy versions (backlog 3.4.1).

A strategy covers one brand and one period (a quarter, a year). It is written as a draft,
sent for review, and approved by a person who may approve strategies and did not write it.
An approved version never changes (a database trigger, migration 0041); a later version for
the same period supersedes it when that one is approved. Versions are never deleted.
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
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# draft: being written. in_review: sent for approval. approved: the brand's strategy for the
# period. superseded: a later approved version replaced it.
STRATEGY_STATUSES = ("draft", "in_review", "approved", "superseded")
OPEN_STRATEGY = ("draft", "in_review")
REALMS = ("live", "demo", "test")
CREATORS = ("user", "agent")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MarketingStrategy(IdMixin, TimestampMixin, Base):
    __tablename__ = "marketing_strategy"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "period_start", "period_end", "version"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
        ),
        CheckConstraint(_in("status", STRATEGY_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("period_end > period_start", name="period_order"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status IN ('approved', 'superseded')) = (approved_at IS NOT NULL)",
            name="approved_has_time",
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)", name="superseded_has_time"
        ),
        # One version being written or reviewed, and one approved, per brand and period.
        Index(
            "uq_marketing_strategy_open",
            "brand_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where="status IN ('draft', 'in_review')",
        ),
        Index(
            "uq_marketing_strategy_approved",
            "brand_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where="status = 'approved'",
        ),
        Index("ix_marketing_strategy_brand", "brand_id", "period_start", "version"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text)
    # [{key, name, description, mix_target_pct}] (service.check_pillars).
    pillars: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # The brand's objectives this strategy pursues (checked by the service; no FK on arrays).
    objective_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(12), default="draft")
    data_realm: Mapped[str] = mapped_column(String(10))
    # The version this one was copied from, if any (for the history and diff).
    based_on_id: Mapped[UUID | None]
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by_id: Mapped[UUID | None]
    # Set when sent back to draft by someone else, or when approved.
    review_note: Mapped[str | None] = mapped_column(String(1000))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_id: Mapped[UUID | None]
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_id: Mapped[UUID | None]
