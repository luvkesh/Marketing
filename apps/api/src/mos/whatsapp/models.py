"""The brand's WhatsApp message templates (backlog 6.6.1) and broadcasts (6.6.2)."""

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
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# Ours, on the way to Meta: queued (a person asked; the workflow submits it), waiting for an
# approval the gateway wants, or sent with the answer lost (unknown: read before sending
# again). Then Meta's review as the product keeps it (mos.connectors.whatsapp_cloud):
# pending, approved, rejected, paused, disabled, deleted. failed: refused before Meta took it.
IN_FLIGHT = ("queued", "awaiting_approval", "unknown")
REVIEWED = ("pending", "approved", "rejected", "paused", "disabled", "deleted")
TEMPLATE_STATUSES = (*IN_FLIGHT, *REVIEWED, "failed")
CATEGORIES = ("MARKETING", "UTILITY", "AUTHENTICATION")
MAX_SUBMIT_ATTEMPTS = 5


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class WhatsAppTemplate(IdMixin, TimestampMixin, Base):
    """One message template of a WhatsApp Business account: one name in one language. Made
    in the product from approved creative and submitted for Meta's review, or made in
    WhatsApp Manager and mirrored. Its status comes from the account's sync; only an
    approved template is ever sent."""

    __tablename__ = "whatsapp_template"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        # Meta: a name is unique per language in an account. One that failed before Meta
        # took it frees its name for another try.
        Index(
            "uq_whatsapp_template_name",
            "integration_account_id",
            "name",
            "language",
            unique=True,
            postgresql_where="status <> 'failed'",
        ),
        UniqueConstraint("integration_account_id", "platform_ref"),
        CheckConstraint(_in("status", TEMPLATE_STATUSES), name="status_valid"),
        CheckConstraint(_in("category", CATEGORIES), name="category_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("name ~ '^[a-z0-9_]+$'", name="name_valid"),
        CheckConstraint("jsonb_typeof(components) = 'array'", name="components_list"),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_SUBMIT_ATTEMPTS}", name="attempts_range"),
        # Ours names who asked; a mirrored one names nobody and was never on its way.
        CheckConstraint(
            f"NOT {_in('status', IN_FLIGHT)} OR requested_by IS NOT NULL", name="sent_by_a_person"
        ),
        CheckConstraint(
            "(adaptation_id IS NULL) = (requested_by IS NULL)", name="ours_or_mirrored"
        ),
        CheckConstraint(
            f"NOT {_in('status', REVIEWED)} OR platform_ref IS NOT NULL", name="reviewed_has_ref"
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        Index("ix_whatsapp_template_account", "integration_account_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    # The approved whatsapp/broadcast adaptation it was made from (ours only).
    adaptation_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(15))
    category: Mapped[str] = mapped_column(String(20))
    # Header, body, footer and buttons as Meta takes and returns them.
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    # Meta's own word for its status, and its id of the template.
    platform_status: Mapped[str | None] = mapped_column(String(30))
    platform_ref: Mapped[str | None] = mapped_column(String(64))
    # Why it failed or what is not known yet; Meta's rejection or pause reason.
    reason: Mapped[str | None] = mapped_column(String(1000))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_request_id: Mapped[UUID | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The newest sync that read it.
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


# Broadcasts (backlog 6.6.2), kept as email campaigns are (mos.email.models): draft, then
# queued or awaiting_approval once a person asks to send it, sending while batches go,
# then sent, failed (with the reason) or cancelled.
BROADCAST_STATUSES = (
    "draft",
    "queued",
    "awaiting_approval",
    "sending",
    "sent",
    "failed",
    "cancelled",
)
BROADCAST_IN_FLIGHT = ("queued", "awaiting_approval", "sending")
# As email messages: sending is taken into a batch and committed before the batch goes, so
# a send whose answer was never recorded reads as unknown (it may have gone; never sent
# again), not pending.
MESSAGE_STATUSES = ("pending", "sending", "sent", "failed", "unknown", "skipped")
# What Meta's status webhooks said became of a message it took (backlog 6.6.2): it reached
# the phone, was read there, or could not be delivered. Moves only forward (a trigger).
DELIVERIES = ("delivered", "read", "failed")
MAX_TAGS = 10
# Named recipients of one send planned by another module (booking follow-ups).
MAX_CONTACT_IDS = 1000
MAX_RECIPIENTS = 100_000


class WhatsAppBroadcast(IdMixin, TimestampMixin, Base):
    """An approved template made from the brand's approved creative, sent from its WhatsApp
    account to the contacts who agreed to WhatsApp messages and carry one of its tags (all
    of them with no tags). The recipients are chosen and the most it can cost reserved
    when a person asks to send it; one gateway request decides it, and each batch reads
    consent and the suppression list again."""

    __tablename__ = "whatsapp_broadcast"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "template_id"],
            [
                "whatsapp_template.organization_id",
                "whatsapp_template.brand_id",
                "whatsapp_template.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        UniqueConstraint("organization_id", "idempotency_key"),
        CheckConstraint(_in("status", BROADCAST_STATUSES), name="status_valid"),
        CheckConstraint(_in("category", ("MARKETING", "UTILITY")), name="category_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"cardinality(audience_tags) <= {MAX_TAGS}", name="tags_limited"),
        CheckConstraint(
            f"contact_ids IS NULL OR cardinality(contact_ids) BETWEEN 1 AND {MAX_CONTACT_IDS}",
            name="contact_ids_limited",
        ),
        CheckConstraint("batches >= 0 AND recipient_count >= 0", name="counts_valid"),
        # A draft was never asked to send; a cancelled row may be either (a cancelled draft).
        CheckConstraint(
            "CASE status WHEN 'draft' THEN (requested_by IS NULL AND requested_at IS NULL"
            " AND idempotency_key IS NULL) WHEN 'cancelled' THEN true"
            " ELSE NOT (requested_by IS NULL AND requested_at IS NULL"
            " AND idempotency_key IS NULL) END",
            name="sent_has_requester",
        ),
        # Asked to send, it states the most it can cost and the days it may send and be
        # charged on.
        CheckConstraint(
            "CASE status WHEN 'draft' THEN currency IS NULL WHEN 'cancelled' THEN true"
            " ELSE currency IS NOT NULL END"
            " AND (currency IS NULL OR (reserved_minor > 0 AND send_until IS NOT NULL"
            " AND reserved_until >= send_until))",
            name="sent_has_reservation",
        ),
        CheckConstraint(
            "(status IN ('sent', 'failed', 'cancelled')) = (finished_at IS NOT NULL)",
            name="settled_has_time",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'cancelled') OR reason IS NOT NULL", name="says_why"
        ),
        Index("ix_whatsapp_broadcast_brand", "brand_id", "created_at"),
        Index("ix_whatsapp_broadcast_account", "integration_account_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    template_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    # The template as it was when the broadcast was written: each batch checks it is still
    # approved and in the same category (Meta may change it, and the price with it).
    template_name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(15))
    category: Mapped[str] = mapped_column(String(20))
    audience_tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), server_default=text("'{}'"))
    # Only these contacts (of those the tags and consent allow), when set: a send another
    # module plans for named people (booking follow-ups, mos.recovery). Not set by people.
    contact_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    reason: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    action_request_id: Mapped[UUID | None]
    recipient_count: Mapped[int] = mapped_column(Integer, default=0)
    # Batches handed to the platform so far; the next batch's number is one more.
    batches: Mapped[int] = mapped_column(Integer, default=0)
    # What was reserved when a person asked to send it (mos.budget.exposure): the currency
    # Meta bills the account in, the most it can cost, the last day a batch may go (UTC)
    # and the last day a message may still be delivered and charged.
    currency: Mapped[str | None] = mapped_column(String(3))
    reserved_minor: Mapped[int | None] = mapped_column(BigInteger)
    send_until: Mapped[date | None] = mapped_column(Date)
    reserved_until: Mapped[date | None] = mapped_column(Date)
    # The account's messaging limit as read then (None: unlimited) and Meta's word for it.
    messaging_limit: Mapped[int | None] = mapped_column(Integer)
    platform_limit: Mapped[str | None] = mapped_column(String(30))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When what it costs became final (``mos.whatsapp.costs``): no message can still be
    # charged, so its budget reservation counts what Meta charged.
    cost_final_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class BroadcastMessage(IdMixin, TimestampMixin, Base):
    """One recipient of a broadcast: one message per contact per broadcast, whatever the
    retries (unique). Its key is ``whatsapp-broadcast:<broadcast>:<contact>``, sent as the
    message's callback data. It moves only forward, as an email message does (a trigger
    keeps it so)."""

    __tablename__ = "whatsapp_broadcast_message"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "broadcast_id"],
            [
                "whatsapp_broadcast.organization_id",
                "whatsapp_broadcast.brand_id",
                "whatsapp_broadcast.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
        ),
        UniqueConstraint("broadcast_id", "contact_id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status IN ('pending', 'skipped')) = (batch IS NULL)", name="sent_has_batch"
        ),
        CheckConstraint("(status = 'skipped') = (skip_reason IS NOT NULL)", name="skip_has_why"),
        CheckConstraint(
            f"delivery IS NULL OR ({_in('delivery', DELIVERIES)}"
            " AND status IN ('sending', 'sent', 'unknown'))",
            name="delivery_valid",
        ),
        CheckConstraint(
            "coalesce(delivery IN ('delivered', 'read'), false) = (delivered_at IS NOT NULL)",
            name="delivered_has_time",
        ),
        CheckConstraint(
            "coalesce(delivery = 'read', false) = (read_at IS NOT NULL)", name="read_has_time"
        ),
        CheckConstraint(
            "charge_per_thousand IS NULL OR (charge_per_thousand >= 0"
            " AND pricing_type IS NOT NULL)",
            name="charge_priced",
        ),
        # A contact's broadcast messages, for their timeline and lead score.
        Index("ix_whatsapp_broadcast_message_contact", "contact_id", "created_at"),
        Index(
            "ix_whatsapp_broadcast_message_open",
            "broadcast_id",
            "status",
            "id",
            postgresql_where=text("status IN ('pending', 'sending')"),
        ),
        # What went out in the last 24 hours, against the messaging limit.
        Index(
            "ix_whatsapp_broadcast_message_sent",
            "broadcast_id",
            "sent_at",
            postgresql_where=text("sent_at IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    broadcast_id: Mapped[UUID]
    contact_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    batch: Mapped[int | None] = mapped_column(Integer)
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(String(500))
    skip_reason: Mapped[str | None] = mapped_column(String(200))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From Meta's status webhooks: what became of it, when, and why it was not delivered.
    delivery: Mapped[str | None] = mapped_column(String(10))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_error: Mapped[str | None] = mapped_column(String(300))
    # Meta's pricing object as given (``regular`` is charged once delivered), kept once.
    pricing_type: Mapped[str | None] = mapped_column(String(40))
    pricing_category: Mapped[str | None] = mapped_column(String(20))
    # What a charged message costs by Meta's rates on its delivery day, in minor units per
    # 1,000 (``mos.connectors.whatsapp_cloud.rates``); 0 when free; None until it is known
    # to be charged, or when no confirmed rate covers it (unpriced, never counted as zero).
    charge_per_thousand: Mapped[int | None] = mapped_column(BigInteger)


def message_key(broadcast_id: UUID, contact_id: UUID) -> str:
    """A message's key: one per contact per broadcast."""
    return f"whatsapp-broadcast:{broadcast_id}:{contact_id}"


def parse_key(key: str | None) -> tuple[UUID, UUID] | None:
    """The broadcast and contact a message key names, or None when it is not one of ours."""
    prefix, _, rest = (key or "").partition(":")
    broadcast, _, contact = rest.partition(":")
    if prefix != "whatsapp-broadcast":
        return None
    try:
        return UUID(broadcast), UUID(contact)
    except ValueError:
        return None
