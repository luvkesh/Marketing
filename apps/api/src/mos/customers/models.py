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

from mos.core.db import Base, IdMixin, brand_fk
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
