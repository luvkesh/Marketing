"""Tracked payment links (backlog EP.1).

- ``payment_payee``: where a brand's UPI payments go: its UPI ID and the name payers see.
  One per brand, set by an owner; every change is audited with the old and new UPI ID.
- ``payment_link``: one link for one offer, post, message or poster: its code (unique in
  the organization, written into each payment's note), where it is used, a fixed amount in
  paise or none (the payer types it), an optional note and campaign. Its terms never
  change (a printed QR code cannot); it is archived instead, and a new one made.
- ``payment_link_open_day``: how often a link's page was opened in a browser, per UTC day.
  A count only: nothing about the visitor is kept.
- ``payment_link_payment``: one payment recorded against a link (backlog P.1.2): its amount
  in paise, when it was paid and the bank's reference number, which is unique per brand so
  a payment counts once. Each is also a first-party order (``customer_order``, source
  ``paylink``), which is what Sales, attribution and the Money page count. A mistake is
  undone (its order is marked undone and counts nowhere), never deleted.
"""

from datetime import date, datetime
from typing import Final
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
    text,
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

PAYMENT_SOURCES = ("manual", "razorpay")
PROVIDERS = ("razorpay",)
EVENT_OUTCOMES = ("counted", "already_counted", "unmatched", "ignored", "refused")
PAYMENT_STATUSES = ("counted", "undone")
MAX_REFERENCE = 40
PLACEMENTS = ("whatsapp", "instagram", "facebook", "email", "website", "poster", "other")
# A tracked link may also be one person's own link for a post the team shares (Team
# Megaphone, ``mos.advocacy``): placement ``staff``, made by that module only, and kept off
# the brand's list of links.
STAFF: Final = "staff"
LINK_PLACEMENTS = (*PLACEMENTS, STAFF)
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
        CheckConstraint(
            "razorpay_qr_id IS NULL OR razorpay_qr_id ~ '^qr_[A-Za-z0-9]+$'",
            name="razorpay_qr_format",
        ),
        Index(
            "uq_payment_link_razorpay_qr",
            "organization_id",
            "razorpay_qr_id",
            unique=True,
            postgresql_where=text("razorpay_qr_id IS NOT NULL"),
        ),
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
    # The id of the QR code the brand made for this link in its own Razorpay account
    # (backlog P.1.4): payments Razorpay reports on it are counted on this link.
    razorpay_qr_id: Mapped[str | None] = mapped_column(String(40))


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


class PaymentLinkPayment(IdMixin, Base):
    __tablename__ = "payment_link_payment"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["payment_link.organization_id", "payment_link.brand_id", "payment_link.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "brand_id", "reference"),
        UniqueConstraint("order_id"),
        Index("ix_payment_link_payment_link", "link_id", "paid_at"),
        CheckConstraint(_in("source", PAYMENT_SOURCES), name="source_valid"),
        CheckConstraint(_in("status", PAYMENT_STATUSES), name="status_valid"),
        CheckConstraint("currency = 'INR'", name="currency_inr"),
        CheckConstraint(
            f"amount_minor BETWEEN {MIN_AMOUNT_MINOR} AND {MAX_AMOUNT_MINOR}", name="amount_range"
        ),
        CheckConstraint("reference ~ '^[A-Z0-9]+$'", name="reference_format"),
        CheckConstraint("(status = 'undone') = (undone_at IS NOT NULL)", name="undone_when"),
        CheckConstraint("status <> 'undone' OR undone_reason IS NOT NULL", name="undone_why"),
        Index(
            "uq_payment_link_payment_provider_payment",
            "organization_id",
            "provider_payment_id",
            unique=True,
            postgresql_where=text("provider_payment_id IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    link_id: Mapped[UUID]
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The bank's reference number for the payment (UPI calls it the UTR), upper case.
    reference: Mapped[str] = mapped_column(String(MAX_REFERENCE))
    source: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="counted")
    order_id: Mapped[UUID]
    recorded_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undone_by: Mapped[UUID | None]
    undone_reason: Mapped[str | None] = mapped_column(String(200))
    # The provider's own id for the payment (Razorpay ``pay_...``), for payments it reported.
    provider_payment_id: Mapped[str | None] = mapped_column(String(40))


class PaymentProviderEvent(IdMixin, Base):
    """One webhook a payment provider sent for a brand, once per event id, and what we did
    with it. Kept so a repeated event changes nothing and so a person can see why a payment
    was or was not counted."""

    __tablename__ = "payment_provider_event"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "provider", "event_id"),
        Index("ix_payment_provider_event_brand", "brand_id", "received_at"),
        CheckConstraint(_in("provider", PROVIDERS), name="provider_valid"),
        CheckConstraint(_in("outcome", EVENT_OUTCOMES), name="outcome_valid"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(String(200))
    payment_id: Mapped[UUID | None]
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


MAX_URL = 2000


class TrackedLink(IdMixin, TimestampMixin, Base):
    """A link to the brand's own page that we tag and count (backlog P.1.5): its public
    address counts the click and sends the visitor on with UTM values naming this link."""

    __tablename__ = "tracked_link"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
        ),
        # The planned post the link was made for (migration 0435).
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            [
                "calendar_entry.organization_id",
                "calendar_entry.brand_id",
                "calendar_entry.id",
            ],
            name="fk_tracked_link_calendar_entry",
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("organization_id", "code"),
        Index("ix_tracked_link_brand", "brand_id", "status", "created_at"),
        Index(
            "ix_tracked_link_calendar_entry",
            "organization_id",
            "calendar_entry_id",
            postgresql_where=text("calendar_entry_id IS NOT NULL"),
        ),
        CheckConstraint(_in("placement", LINK_PLACEMENTS), name="placement_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("code ~ '^[A-Z2-9]+$'", name="code_format"),
        CheckConstraint("url LIKE 'https://%'", name="url_https"),
        CheckConstraint("length(name) > 0", name="name_given"),
        CheckConstraint("(status = 'archived') = (archived_at IS NOT NULL)", name="archived_when"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(CODE_LENGTH))
    # What visitors read on the bio page, and what the team calls it.
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    placement: Mapped[str] = mapped_column(String(12))
    url: Mapped[str] = mapped_column(String(MAX_URL))
    campaign_id: Mapped[UUID | None]
    # The planned post it was made for: orders that came through it are that post's.
    calendar_entry_id: Mapped[UUID | None]
    # Shown on the brand's link page (for an Instagram bio), in this order.
    on_bio: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_by: Mapped[UUID | None]
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None]


class TrackedLinkClickDay(Base):
    __tablename__ = "tracked_link_click_day"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["tracked_link.organization_id", "tracked_link.brand_id", "tracked_link.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("clicks >= 1", name="clicks_counted"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    link_id: Mapped[UUID] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    clicks: Mapped[int] = mapped_column(Integer)


class ShortAddress(IdMixin, TimestampMixin, Base):
    """A short code that stands for one public address of one organization: a tracked link
    (``go``), a brand's link page (``bio``) or a payment link's page (``pay``). The code is
    unique across all organizations. Rows are never changed. The public lookup goes through
    the database function ``mos_short_address``, which answers for one code at a time, so no
    tenant can list another's codes."""

    __tablename__ = "short_address"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("code"),
        UniqueConstraint("organization_id", "kind", "target_id"),
        CheckConstraint("kind IN ('go', 'bio', 'pay')", name="kind_valid"),
        CheckConstraint("code ~ '^[A-Z2-9]+$'", name="code_format"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(CODE_LENGTH))
    kind: Mapped[str] = mapped_column(String(3))
    # The tracked link, the brand (its link page) or the payment link.
    target_id: Mapped[UUID]
