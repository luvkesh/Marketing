"""Marketing strategy versions and the campaign tree (backlog 3.4.1).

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


# planned: not started. active: running. on_hold: stopped for now (a planning status; the
# governance pause switches are separate). completed / cancelled: finished, never reopened.
CAMPAIGN_STATUSES = ("planned", "active", "on_hold", "completed", "cancelled")
CAMPAIGN_TYPES = (
    "always_on",
    "launch",
    "seasonal",
    "promotion",
    "brand_building",
    "performance",
    "other",
)


class Campaign(IdMixin, TimestampMixin, Base):
    """A node of the brand's campaign tree (PRD PLN-01): a programme, its campaigns and their
    flights, at most ``planning.campaigns.MAX_DEPTH`` levels deep."""

    __tablename__ = "campaign"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "parent_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "strategy_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
        ),
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="status_valid"),
        CheckConstraint(_in("campaign_type", CAMPAIGN_TYPES), name="type_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="date_order"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
        CheckConstraint(
            "status NOT IN ('on_hold', 'cancelled') OR status_reason IS NOT NULL",
            name="hold_or_cancel_why",
        ),
        Index("ix_campaign_brand", "brand_id", "status", "start_date"),
        Index("ix_campaign_parent", "parent_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    parent_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(200))
    campaign_type: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date] = mapped_column(Date)
    # NULL: open-ended (always-on).
    end_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="planned")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    # Checked by the service: objectives of the brand, KPI keys in the registry.
    objective_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    kpi_keys: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    # The approved strategy version it carries out, if any.
    strategy_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
