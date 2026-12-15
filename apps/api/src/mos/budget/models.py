"""Budgets (backlog 7.1.1; DATABASE_SCHEMA.md §2.6).

- ``budget``: a spending limit of an organization, narrowed to a brand, a channel and a
  planning campaign or not, in one currency, for every period (day, week, month, quarter or
  year) from its first day, or once in total between two days. Retired, never deleted:
  reservations (7.1.2) will name it.
- ``budget_revision``: append-only; the budget as each change left it, version 1 being how
  it was made, with who changed it and why.
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# Calendar periods in the budget's time zone (weeks start on Monday), each its own limit;
# ``total`` is one limit for every day from ``starts_on`` to ``ends_on``.
PERIODS = ("day", "week", "month", "quarter", "year", "total")
STATUSES = ("active", "retired")
MAX_LIMIT_MINOR = 10**15


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Budget(IdMixin, TimestampMixin, Base):
    __tablename__ = "budget"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        CheckConstraint(_in("period", PERIODS), name="period_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            f"limit_minor > 0 AND limit_minor <= {MAX_LIMIT_MINOR}", name="limit_range"
        ),
        CheckConstraint("channel IS NULL OR channel ~ '^[a-z0-9_]+$'", name="channel_format"),
        CheckConstraint("campaign_id IS NULL OR brand_id IS NOT NULL", name="campaign_in_brand"),
        CheckConstraint("period <> 'total' OR ends_on IS NOT NULL", name="total_has_end"),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="dates_ordered"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status = 'retired') = (retired_at IS NOT NULL)"
            " AND (retired_at IS NULL) = (retired_by IS NULL)",
            name="retired_complete",
        ),
        Index(
            "ix_budget_active", "organization_id", "brand_id", postgresql_where="status = 'active'"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID | None]
    channel: Mapped[str | None] = mapped_column(String(40))
    campaign_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(120))
    period: Mapped[str] = mapped_column(String(10))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    time_zone: Mapped[str] = mapped_column(String(64))
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    # Hard: nothing may reserve past it, whoever approves. Soft: past it needs an owner.
    hard: Mapped[bool] = mapped_column(Boolean, default=True)
    # Protected: its money cannot be moved to another budget (reallocation, later in P7).
    protected: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class BudgetRevision(IdMixin, Base):
    __tablename__ = "budget_revision"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "budget_id"],
            ["budget.organization_id", "budget.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("budget_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            f"limit_minor > 0 AND limit_minor <= {MAX_LIMIT_MINOR}", name="limit_range"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    budget_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    hard: Mapped[bool] = mapped_column(Boolean)
    protected: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(10))
    # Whether this change loosened the budget (more money, soft, unprotected or retired):
    # only an owner signed in with a second factor makes such a change.
    loosened: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(String(500))
    changed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
