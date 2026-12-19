"""Tracked payment links (backlog EP.1).

- ``payment_payee``: where a brand's UPI payments go: its UPI ID and the name payers see.
  One per brand, set by an owner; every change is audited with the old and new UPI ID.
- ``payment_link``: one link for one offer, post, message or poster: its code (unique in
  the organization, written into each payment's note), where it is used, a fixed amount in
  paise or none (the payer types it), an optional note and campaign. Its terms never
  change (a printed QR code cannot); it is archived instead, and a new one made.
- ``payment_link_open_day``: how often a link's page was opened in a browser, per UTC day.
  A count only: nothing about the visitor is kept.
"""

from datetime import date, datetime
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
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk
from mos.paylinks.upi import (
    MAX_AMOUNT_MINOR,
    MAX_NOTE,
    MAX_PAYEE_NAME,
    MAX_UPI_ID,
    MIN_AMOUNT_MINOR,
    UPI_ID,
)

PLACEMENTS = ("whatsapp", "instagram", "facebook", "email", "website", "poster", "other")
STATUSES = ("active", "archived")
CODE_LENGTH = 8
MAX_NAME = 120


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class PaymentPayee(IdMixin, TimestampMixin, Base):
    __tablename__ = "payment_payee"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id"),
        CheckConstraint(f"upi_id ~ '{UPI_ID}'", name="upi_id_format"),
        CheckConstraint("length(payee_name) > 0", name="payee_name_given"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    upi_id: Mapped[str] = mapped_column(String(MAX_UPI_ID))
    payee_name: Mapped[str] = mapped_column(String(MAX_PAYEE_NAME))
    # A merchant UPI ID (from a bank or payment provider's business account) takes a
    # transaction reference; a personal one does not.
    merchant: Mapped[bool] = mapped_column(Boolean)
    updated_by: Mapped[UUID | None]


class PaymentLink(IdMixin, TimestampMixin, Base):
    __tablename__ = "payment_link"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("organization_id", "code"),
        Index("ix_payment_link_brand", "brand_id", "status", "created_at"),
        CheckConstraint(_in("placement", PLACEMENTS), name="placement_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("code ~ '^[A-Z2-9]+$'", name="code_format"),
        CheckConstraint("currency = 'INR'", name="currency_inr"),
        CheckConstraint(
            f"amount_minor IS NULL OR amount_minor BETWEEN {MIN_AMOUNT_MINOR} AND "
            f"{MAX_AMOUNT_MINOR}",
            name="amount_range",
        ),
        CheckConstraint("length(name) > 0", name="name_given"),
        CheckConstraint("(status = 'archived') = (archived_at IS NOT NULL)", name="archived_when"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(CODE_LENGTH))
    # What the link is for, in the brand's words ("Diwali poster, shop window").
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    placement: Mapped[str] = mapped_column(String(12))
    # Paise; NULL lets the payer type the amount.
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    note: Mapped[str | None] = mapped_column(String(MAX_NOTE))
    campaign_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_by: Mapped[UUID | None]
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None]


class PaymentLinkOpenDay(Base):
    __tablename__ = "payment_link_open_day"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["payment_link.organization_id", "payment_link.brand_id", "payment_link.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("opens >= 1", name="opens_counted"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    link_id: Mapped[UUID] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    opens: Mapped[int] = mapped_column(Integer)
