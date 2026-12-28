"""Contacts, consent events and suppressions (backlog 6.5.1, 6.5.2)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

CHANNELS = ("email", "whatsapp")
PURPOSES = ("marketing",)
CONSENT_STATUSES = ("opted_in", "opted_out")
# How a consent event was recorded: a person entered it (manual), a file brought it
# (import), a sign-up form, a confirmed double opt-in, an unsubscribe link, or a WhatsApp
# "stop" message.
# ``marketing_stopped``: Meta reported that the customer stopped the business's marketing
# messages in WhatsApp (error 131050 on a broadcast's message).
# ``resubscribe`` and ``whatsapp_start``: the customer rejoined on their own, from the email
# unsubscribe page or by writing START (``mos.contacts.service.rejoin``).
CONSENT_METHODS = (
    "manual",
    "import",
    "form",
    "double_opt_in",
    "unsubscribe",
    "whatsapp_stop",
    "marketing_stopped",
    "resubscribe",
    "whatsapp_start",
)
# How a contact came to be: entered, imported, from a sign-up form, a WhatsApp message
# the customer sent (messaging the brand is not consent to marketing), or the form in an
# ad (``ad_form``: sending it is consent only where its consent box was ticked).
CONTACT_SOURCES = ("manual", "import", "form", "whatsapp", "ad_form")
SUPPRESSION_REASONS = ("unsubscribe", "hard_bounce", "complaint", "whatsapp_opt_out", "manual")
MAX_TAGS = 20
MAX_TAG = 40


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Contact(IdMixin, TimestampMixin, Base):
    """A person a brand may reach, by email address, phone number or both. Addresses are
    kept as normalized (lower-case email, E.164 phone) with a keyed hash to find them; one
    contact per address per brand."""

    __tablename__ = "contact"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="has_address"),
        CheckConstraint("(email IS NULL) = (email_hash IS NULL)", name="email_hashed"),
        CheckConstraint("(phone IS NULL) = (phone_hash IS NULL)", name="phone_hashed"),
        CheckConstraint("email IS NULL OR email = lower(email)", name="email_normalized"),
        CheckConstraint(r"phone IS NULL OR phone ~ '^\+[1-9][0-9]{6,14}$'", name="phone_e164"),
        CheckConstraint(f"cardinality(tags) <= {MAX_TAGS}", name="tags_limit"),
        CheckConstraint(_in("source", CONTACT_SOURCES), name="source_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index(
            "uq_contact_email",
            "brand_id",
            "email_hash",
            unique=True,
            postgresql_where=text("email_hash IS NOT NULL"),
        ),
        Index(
            "uq_contact_phone",
            "brand_id",
            "phone_hash",
            unique=True,
            postgresql_where=text("phone_hash IS NOT NULL"),
        ),
        Index("ix_contact_tags", "tags", postgresql_using="gin"),
        # Counts of one realm (the summary's live and sample numbers).
        Index("ix_contact_realm", "organization_id", "brand_id", "data_realm"),
        # The list and the export, newest first.
        Index(
            "ix_contact_newest",
            "organization_id",
            "brand_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    email: Mapped[str | None] = mapped_column(String(254))
    email_hash: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(String(16))
    phone_hash: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(200))
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(MAX_TAG)), default=list, server_default=text("'{}'")
    )
    source: Mapped[str] = mapped_column(String(10))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class ConsentEvent(IdMixin, Base):
    """A person agreeing to, or withdrawing from, one channel for one purpose. Append-only:
    the newest event by ``occurred_at`` (then by when it was recorded) is the contact's
    consent. An opt-in names the notice they agreed to and how we know."""

    __tablename__ = "consent_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint(_in("purpose", PURPOSES), name="purpose_valid"),
        CheckConstraint(_in("status", CONSENT_STATUSES), name="status_valid"),
        CheckConstraint(_in("method", CONSENT_METHODS), name="method_valid"),
        CheckConstraint(
            "status <> 'opted_in' OR (notice_version IS NOT NULL AND length(evidence) > 0)",
            name="opt_in_has_evidence",
        ),
        CheckConstraint("occurred_at <= recorded_at + interval '5 minutes'", name="not_future"),
        # The newest event per contact, channel and purpose, in the order that picks it,
        # with the status kept in the index.
        Index(
            "ix_consent_event_latest",
            "contact_id",
            "channel",
            "purpose",
            text("occurred_at DESC"),
            text("recorded_at DESC"),
            text("id DESC"),
            postgresql_include=["status"],
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    contact_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(10))
    purpose: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    notice_version: Mapped[str | None] = mapped_column(String(60))
    method: Mapped[str] = mapped_column(String(20))
    evidence: Mapped[str] = mapped_column(String(500))
    source_ref: Mapped[str | None] = mapped_column(String(100))
    recorded_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class Suppression(IdMixin, Base):
    """An address the organization never sends marketing to on a channel, kept as its
    keyed hash only, so it stays suppressed after its contact is gone and when it is
    imported again. Rows are never removed: a person may lift one (a customer who sent
    STOP by mistake), which keeps the row with who lifted it, when and why. At most one row
    per address and channel is in force (not lifted)."""

    __tablename__ = "suppression"
    __table_args__ = (
        Index(
            "uq_suppression_in_force",
            "organization_id",
            "channel",
            "address_hash",
            unique=True,
            postgresql_where=text("lifted_at IS NULL"),
        ),
        CheckConstraint(
            "(lifted_at IS NULL AND lifted_by IS NULL AND lift_note IS NULL)"
            " OR (lifted_at IS NOT NULL AND lift_note IS NOT NULL)",
            name="lift_complete",
        ),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint(_in("reason", SUPPRESSION_REASONS), name="reason_valid"),
        CheckConstraint(
            "channel = 'whatsapp' OR reason <> 'whatsapp_opt_out'", name="reason_fits_channel"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    channel: Mapped[str] = mapped_column(String(10))
    address_hash: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(200))
    # The brand it came from. No foreign key: a suppression outlives its brand, and it
    # holds for every brand of the organization.
    brand_id: Mapped[UUID | None]
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The person who lifted it; none when the customer rejoined on their own.
    lifted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    lift_note: Mapped[str | None] = mapped_column(String(500))
