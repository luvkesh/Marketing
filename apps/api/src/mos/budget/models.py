"""Budgets (backlog 7.1.1; DATABASE_SCHEMA.md §2.6).

- ``budget``: a spending limit of an organization, narrowed to a brand, a channel and a
  planning campaign or not, in one currency, for every period (day, week, month, quarter or
  year) from its first day, or once in total between two days. Retired, never deleted:
  reservations (7.1.2) will name it.
- ``budget_revision``: append-only; the budget as each change left it, version 1 being how
  it was made, with who changed it and why.
- ``budget_reservation`` (7.1.2): what one action request holds in one window of one
  budget: the most it could spend there. Held when the gateway decides, committed when it
  is executed (money may move from the first call), released when it fails, is rejected or
  its approval expires; a hold not executed by ``expires_at`` stops counting. Rows are
  never deleted. ``campaign_ref`` names the ad campaign it is for, once known (7.1.3). A
  budget change's reservation replaces the campaign's earlier ones from ``replaces_from``
  (``mos.budget.ledger``): ``exposure`` keeps the spend each was held for, so the days
  before can still be counted, ``seq`` which came first, and ``applied_at`` when the
  platform said the action ran.
- ``spend_record`` (7.1.3): what one campaign of a brand's ad account spent on one day, as
  the platform last reported it: estimated while the platform may still revise the day,
  then confirmed. One row per account, campaign and day, so a restated day replaces its
  amount and never adds to it.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# Calendar periods in the budget's time zone (weeks start on Monday), each its own limit;
# ``total`` is one limit for every day from ``starts_on`` to ``ends_on``.
PERIODS = ("day", "week", "month", "quarter", "year", "total")
STATUSES = ("active", "retired")
RESERVATION_STATUSES = ("held", "committed", "released")
SPEND_KINDS = ("estimated", "confirmed")
REALMS = ("live", "demo", "test")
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


class BudgetReservation(IdMixin, Base):
    __tablename__ = "budget_reservation"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "budget_id"],
            ["budget.organization_id", "budget.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("action_request_id", "budget_id", "window_start"),
        CheckConstraint(_in("status", RESERVATION_STATUSES), name="status_valid"),
        CheckConstraint(
            f"amount_minor > 0 AND amount_minor <= {MAX_LIMIT_MINOR}", name="amount_range"
        ),
        CheckConstraint("window_end > window_start", name="window_ordered"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "(status = 'committed') = (committed_at IS NOT NULL) OR status = 'released'",
            name="committed_complete",
        ),
        CheckConstraint(
            "(status = 'released') = (released_at IS NOT NULL)"
            " AND (released_at IS NULL) = (release_reason IS NULL)",
            name="released_complete",
        ),
        CheckConstraint(
            "replaces_from IS NULL OR (exposure IS NOT NULL AND campaign_ref IS NOT NULL)",
            name="replaces_named",
        ),
        CheckConstraint("applied_at IS NULL OR committed_at IS NOT NULL", name="applied_committed"),
        CheckConstraint("(settled_minor IS NULL) = (settled_at IS NULL)", name="settled_complete"),
        CheckConstraint(
            "settled_minor IS NULL OR (settled_minor >= 0 AND settled_minor < amount_minor"
            " AND committed_at IS NOT NULL)",
            name="settled_lower",
        ),
        Index("ix_budget_reservation_window", "budget_id", "window_start"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    budget_id: Mapped[UUID]
    action_request_id: Mapped[UUID] = mapped_column(index=True)
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)  # excluded
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(10), default="held")
    # Over a soft budget: held only with an owner's approval.
    over_soft: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(20))
    # The ad campaign the spend is for (the platform's id): from the payload of a change to
    # a campaign, or the platform's answer once a new one is made. The ledger counts a
    # campaign's spend against its reservations, the larger of the two (7.1.3).
    campaign_ref: Mapped[str | None] = mapped_column(String(300))
    # Which reservation came first: a later budget change replaces earlier ones (7.4.3).
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    # The spend it was held for (``Exposure.as_json``), so its days can be cut.
    exposure: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # From this day the campaign's earlier reservations stop counting.
    replaces_from: Mapped[date | None] = mapped_column(Date)
    # When the platform said the action ran (its outcome is no longer in doubt).
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Settled (``mos.budget.ledger.settle``): what the action is now known to cost at most
    # in this window, below ``amount_minor``; counted instead of it, and never raised again.
    settled_minor: Mapped[int | None] = mapped_column(BigInteger)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    @property
    def counted_minor(self) -> int:
        """What it counts while held or committed: settled, or what it held."""
        return self.amount_minor if self.settled_minor is None else self.settled_minor


class SpendRecord(IdMixin, TimestampMixin, Base):
    __tablename__ = "spend_record"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "sync_run_id"], ["sync_run.organization_id", "sync_run.id"]
        ),
        UniqueConstraint("integration_account_id", "campaign_ref", "day"),
        CheckConstraint(_in("kind", SPEND_KINDS), name="kind_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            f"amount_minor >= 0 AND amount_minor <= {MAX_LIMIT_MINOR}", name="amount_range"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint("revisions >= 0", name="revisions_positive"),
        CheckConstraint(
            "(kind = 'confirmed') = (confirmed_at IS NOT NULL)", name="confirmed_complete"
        ),
        Index("ix_spend_record_day", "organization_id", "currency", "day"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # The platform's campaign id (Meta) or resource name (Google).
    campaign_ref: Mapped[str] = mapped_column(String(300))
    # A day of the ad account's time zone.
    day: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(10))
    data_realm: Mapped[str] = mapped_column(String(10))
    # The read that last changed the amount or the kind (its raw response is kept).
    sync_run_id: Mapped[UUID]
    # How many times a later read changed the amount.
    revisions: Mapped[int] = mapped_column(Integer, default=0)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
