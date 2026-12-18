"""Customer group snapshots (backlog H.1.2).

- ``customer_group_snapshot``: one computation of the brand's groups for a window of
  orders in one currency and data realm, under one rule version. ``status`` is ``ready``
  or ``unavailable`` (with the reason: no orders, too few customers); counts and value per
  group are kept in ``groups`` so the page never recomputes them.
- ``customer_group_member``: each customer's measures, scores and group in a snapshot,
  by customer reference only (a keyed hash: no address is kept here).

Snapshots are never changed once made; a new one is made instead. Rows are removed only
with their organization (purge) or by the cascade from the snapshot.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk
from mos.customers.rfm import GROUP_KEYS

MIN_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 1095


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CustomerGroupSnapshot(IdMixin, Base):
    __tablename__ = "customer_group_snapshot"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        Index("ix_customer_group_snapshot_brand", "brand_id", "created_at"),
        CheckConstraint("status IN ('ready', 'unavailable')", name="status_valid"),
        CheckConstraint("(status = 'unavailable') = (reason IS NOT NULL)", name="reason_given"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            f"window_days BETWEEN {MIN_WINDOW_DAYS} AND {MAX_WINDOW_DAYS}", name="window_range"
        ),
        CheckConstraint(
            "customers >= 0 AND orders >= 0 AND left_out_orders >= 0", name="counts_positive"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # The last day counted (in the brand's time zone) and how many days back from it.
    as_of: Mapped[date] = mapped_column(Date)
    window_days: Mapped[int] = mapped_column(SmallInteger)
    currency: Mapped[str] = mapped_column(String(3))
    data_realm: Mapped[str] = mapped_column(String(10))
    rule_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(String(200))
    customers: Mapped[int] = mapped_column(Integer)
    orders: Mapped[int] = mapped_column(Integer)
    # Orders in the window not counted: no customer, another currency, or fully refunded.
    left_out_orders: Mapped[int] = mapped_column(Integer)
    left_out: Mapped[dict[str, int]] = mapped_column(JSONB)
    # {group: {"customers": n, "value_minor": n, "orders": n}} for every group key.
    groups: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class CustomerGroupMember(IdMixin, Base):
    __tablename__ = "customer_group_member"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "snapshot_id"],
            [
                "customer_group_snapshot.organization_id",
                "customer_group_snapshot.brand_id",
                "customer_group_snapshot.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("snapshot_id", "customer_ref"),
        Index("ix_customer_group_member_group", "snapshot_id", "group_key"),
        Index("ix_customer_group_member_ref", "organization_id", "customer_ref"),
        CheckConstraint(_in("group_key", GROUP_KEYS), name="group_valid"),
        CheckConstraint(
            "r_score BETWEEN 1 AND 5 AND f_score BETWEEN 1 AND 5 AND m_score BETWEEN 1 AND 5",
            name="scores_range",
        ),
        CheckConstraint(
            "recency_days >= 0 AND frequency >= 1 AND value_minor >= 0", name="measures_range"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    snapshot_id: Mapped[UUID]
    customer_ref: Mapped[str] = mapped_column(String(64))
    recency_days: Mapped[int] = mapped_column(Integer)
    frequency: Mapped[int] = mapped_column(Integer)
    value_minor: Mapped[int] = mapped_column(BigInteger)
    r_score: Mapped[int] = mapped_column(SmallInteger)
    f_score: Mapped[int] = mapped_column(SmallInteger)
    m_score: Mapped[int] = mapped_column(SmallInteger)
    group_key: Mapped[str] = mapped_column(String(20))


# --- referral programmes (backlog H.2.1, H.2.2) -----------------------------------------------

PROGRAMME_STATUSES = ("draft", "active", "ended")
REWARD_KINDS = ("fixed", "percent")
REFERRAL_STATUSES = ("pending", "confirmed", "cancelled", "refused")
MAX_HOLD_DAYS = 90
# Percent rewards are in basis points: 1,000 is 10%.
MAX_BASIS_POINTS = 10_000


def _reward_checks(who: str) -> list[CheckConstraint]:
    return [
        CheckConstraint(_in(f"{who}_reward_kind", REWARD_KINDS), name=f"{who}_kind_valid"),
        CheckConstraint(
            f"{who}_reward_value >= 0 AND ({who}_reward_kind = 'fixed' "
            f"OR {who}_reward_value <= {MAX_BASIS_POINTS})",
            name=f"{who}_value_range",
        ),
        CheckConstraint(
            f"{who}_reward_cap_minor IS NULL OR {who}_reward_cap_minor >= 0",
            name=f"{who}_cap_range",
        ),
    ]


class ReferralProgramme(IdMixin, TimestampMixin, Base):
    """What a brand gives for a referred order. The terms change only while it is a draft;
    a person activates it and ends it. Rewards are recorded here and paid by the brand in
    its own systems: nothing is paid by software."""

    __tablename__ = "referral_programme"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "name"),
        CheckConstraint(_in("status", PROGRAMME_STATUSES), name="status_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="dates_in_order"),
        CheckConstraint("min_order_minor >= 0", name="min_order_range"),
        CheckConstraint(f"hold_days BETWEEN 0 AND {MAX_HOLD_DAYS}", name="hold_range"),
        *_reward_checks("inviter"),
        *_reward_checks("friend"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10))
    # Days in the brand's time zone, both included.
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    inviter_reward_kind: Mapped[str] = mapped_column(String(10))
    inviter_reward_value: Mapped[int] = mapped_column(BigInteger)
    inviter_reward_cap_minor: Mapped[int | None] = mapped_column(BigInteger)
    friend_reward_kind: Mapped[str] = mapped_column(String(10))
    friend_reward_value: Mapped[int] = mapped_column(BigInteger)
    friend_reward_cap_minor: Mapped[int | None] = mapped_column(BigInteger)
    min_order_minor: Mapped[int] = mapped_column(BigInteger)
    first_order_only: Mapped[bool]
    # A referral is confirmed this many days after its order unless refunded before.
    hold_days: Mapped[int] = mapped_column(SmallInteger)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class ReferralCode(IdMixin, Base):
    """One customer's code in one programme; the same customer always gets the same code."""

    __tablename__ = "referral_code"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "programme_id"],
            [
                "referral_programme.organization_id",
                "referral_programme.brand_id",
                "referral_programme.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "code"),
        UniqueConstraint("programme_id", "customer_ref"),
        CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9-]*$'", name="code_format"),
        CheckConstraint("status IN ('active', 'revoked')", name="status_valid"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    programme_id: Mapped[UUID] = mapped_column(index=True)
    code: Mapped[str] = mapped_column(String(40))
    # The inviter, by their keyed customer reference.
    customer_ref: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Referral(IdMixin, TimestampMixin, Base):
    """An order that came with a referral code, once per order: what it earned, or why it
    earned nothing. Pending until ``confirm_after``; a refund before then cancels it."""

    __tablename__ = "referral"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "code_id"],
            ["referral_code.organization_id", "referral_code.brand_id", "referral_code.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("order_id"),
        Index("ix_referral_brand", "brand_id", "ordered_at"),
        Index("ix_referral_by_code", "code_id"),
        CheckConstraint(_in("status", REFERRAL_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status IN ('refused', 'cancelled')) = (reason IS NOT NULL)", name="reason_given"
        ),
        CheckConstraint(
            "inviter_reward_minor >= 0 AND friend_reward_minor >= 0", name="rewards_range"
        ),
        CheckConstraint(
            "status = 'refused' OR (code_id IS NOT NULL AND confirm_after IS NOT NULL)",
            name="matched_has_code",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    order_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(40))
    # NULL when the code is not one of the brand's.
    code_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(40))
    friend_ref: Mapped[str | None] = mapped_column(String(64))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(String(3))
    # The order's value after refunds when last settled.
    order_net_minor: Mapped[int] = mapped_column(BigInteger)
    inviter_reward_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    friend_reward_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    confirm_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- loyalty points (backlog H.2.3) ------------------------------------------------------------

LOYALTY_STATUSES = ("draft", "active", "paused")
LEDGER_KINDS = ("earn", "reverse", "expire", "adjust")
MAX_TIERS = 6


class LoyaltyProgramme(IdMixin, TimestampMixin, Base):
    """A brand's points: ``points_per_unit`` for every whole ``unit_minor`` of an order's
    value after refunds, in ``currency``; tiers by balance; the whole balance lapses after
    ``expiry_days`` without an order (NULL: never). One per brand."""

    __tablename__ = "loyalty_programme"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id"),
        CheckConstraint(_in("status", LOYALTY_STATUSES), name="status_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "unit_minor >= 1 AND points_per_unit BETWEEN 1 AND 10000", name="earn_range"
        ),
        CheckConstraint(
            "expiry_days IS NULL OR expiry_days BETWEEN 30 AND 3650", name="expiry_range"
        ),
        CheckConstraint(f"jsonb_array_length(tiers) <= {MAX_TIERS}", name="tiers_limit"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10))
    starts_on: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    unit_minor: Mapped[int] = mapped_column(BigInteger)
    points_per_unit: Mapped[int] = mapped_column(Integer)
    # [{"name": "Silver", "min_points": 0}, …], lowest first.
    tiers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    expiry_days: Mapped[int | None] = mapped_column(SmallInteger)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class LoyaltyEntry(IdMixin, Base):
    """Append-only points ledger: a customer's balance is the sum of their entries. An
    order earns once (``earn``); a later refund takes back the difference (``reverse``);
    a lapse takes the whole balance (``expire``); a person records a redemption or a
    correction (``adjust``, with a note)."""

    __tablename__ = "loyalty_entry"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "programme_id"],
            [
                "loyalty_programme.organization_id",
                "loyalty_programme.brand_id",
                "loyalty_programme.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        Index("ix_loyalty_entry_customer", "programme_id", "customer_ref", "occurred_at"),
        Index(
            "uq_loyalty_entry_earn",
            "programme_id",
            "order_id",
            unique=True,
            postgresql_where=text("kind = 'earn'"),
        ),
        CheckConstraint(_in("kind", LEDGER_KINDS), name="kind_valid"),
        CheckConstraint("(kind = 'adjust') = (note IS NOT NULL)", name="adjust_has_note"),
        CheckConstraint("kind IN ('adjust', 'expire') OR order_id IS NOT NULL", name="order_given"),
        CheckConstraint(
            "(kind = 'earn' AND points >= 0) OR (kind IN ('reverse', 'expire') AND points <= 0)"
            " OR kind = 'adjust'",
            name="points_sign",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    programme_id: Mapped[UUID]
    customer_ref: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(10))
    points: Mapped[int] = mapped_column(BigInteger)
    order_id: Mapped[UUID | None]
    note: Mapped[str | None] = mapped_column(String(500))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
