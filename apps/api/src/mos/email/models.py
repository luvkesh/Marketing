"""Email campaigns and their messages (backlog 6.5.3)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# draft: written, not sent. queued: a person asked to send it and the gateway allowed it;
# awaiting_approval: the gateway wants an approval first. sending: batches are going out
# (or waiting on a pause or a rate limit). sent: every recipient was settled and at least
# one message went out. failed: stopped, with the reason. cancelled: a person stopped it.
CAMPAIGN_STATUSES = (
    "draft",
    "queued",
    "awaiting_approval",
    "sending",
    "sent",
    "failed",
    "cancelled",
)
IN_FLIGHT = ("queued", "awaiting_approval", "sending")
SETTLED = ("sent", "failed", "cancelled")
# pending: not sent yet. sending: taken into a batch and committed before the batch goes
# to the provider, so a send whose answer was never recorded reads as unknown, not pending.
# sent: the provider took it. failed: the provider refused it. unknown: no answer, so it
# may have gone; never sent again (provider events settle it). skipped: not sent (no
# longer reachable, or the campaign stopped).
MESSAGE_STATUSES = ("pending", "sending", "sent", "failed", "unknown", "skipped")
# What happened to a message after the provider took it (backlog 6.5.4): the provider's
# events, and our own unsubscribe link.
EVENT_KINDS = ("delivery", "bounce", "complaint", "unsubscribe")
BOUNCE_TYPES = ("permanent", "transient")
FORMATS = ("newsletter", "campaign_email")
MAX_TAGS = 10
# Named recipients of one send planned by another module (booking follow-ups).
MAX_CONTACT_IDS = 1000
MAX_RECIPIENTS = 100_000
# The longest subject line kept (RFC 5322 caps a line at 998 characters).
MAX_SUBJECT = 998
# A test send to the person asking (one recipient, their own address): queued until the
# connector worker takes it, awaiting_approval while the gateway wants one, sending once
# taken (committed before it goes to the provider, so a lost answer reads as unknown); then
# sent, failed (with the reason) or unknown (no answer: never sent again).
TEST_STATUSES = ("queued", "awaiting_approval", "sending", "sent", "failed", "unknown")
TEST_OPEN = ("queued", "awaiting_approval", "sending")
# Test sends one person may ask for one campaign in a day.
MAX_TESTS_PER_DAY = 5
# The two subject lines a campaign may test; each recipient gets one of them.
VARIANTS = ("a", "b")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class EmailCampaign(IdMixin, TimestampMixin, Base):
    """An approved email adaptation sent to the brand's contacts who agreed to email and
    carry one of its tags (all of them with no tags), from its email provider account. The
    recipients are chosen when a person asks to send it, and each batch reads their
    consent and the suppression list again. One gateway request decides it."""

    __tablename__ = "email_campaign"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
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
        CheckConstraint(_in("status", CAMPAIGN_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"cardinality(audience_tags) <= {MAX_TAGS}", name="tags_limited"),
        CheckConstraint(
            f"contact_ids IS NULL OR cardinality(contact_ids) BETWEEN 1 AND {MAX_CONTACT_IDS}",
            name="contact_ids_limited",
        ),
        CheckConstraint("batches >= 0 AND recipient_count >= 0", name="counts_valid"),
        CheckConstraint("from_address LIKE '%_@_%'", name="from_is_address"),
        # A draft was never asked to send; a cancelled row may be either (a cancelled draft).
        CheckConstraint(
            "CASE status WHEN 'draft' THEN (requested_by IS NULL AND requested_at IS NULL"
            " AND idempotency_key IS NULL) WHEN 'cancelled' THEN true"
            " ELSE NOT (requested_by IS NULL AND requested_at IS NULL"
            " AND idempotency_key IS NULL) END",
            name="sent_has_requester",
        ),
        CheckConstraint(
            "(status IN ('sent', 'failed', 'cancelled')) = (finished_at IS NOT NULL)",
            name="settled_has_time",
        ),
        CheckConstraint("send_at IS NULL OR requested_at IS NOT NULL", name="scheduled_is_asked"),
        CheckConstraint(
            "(subject_b IS NULL) = (content_hash_b IS NULL)", name="second_subject_hashed"
        ),
        Index("ix_email_campaign_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    adaptation_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    from_name: Mapped[str] = mapped_column(String(100))
    from_address: Mapped[str] = mapped_column(String(254))
    reply_to: Mapped[str | None] = mapped_column(String(254))
    audience_tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), server_default=text("'{}'"))
    # Only these contacts (of those the tags and consent allow), when set: a send another
    # module plans for named people (booking follow-ups, mos.recovery). Not set by people.
    contact_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    # SHA-256 of the subject, preheader and text the gateway decides on.
    content_hash: Mapped[str] = mapped_column(String(64))
    # A second subject line to test: about half the recipients get it instead of the
    # email's own (variant b), chosen at random when the send is asked. Its hash is the
    # same content with this subject.
    subject_b: Mapped[str | None] = mapped_column(String(MAX_SUBJECT))
    content_hash_b: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    reason: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    action_request_id: Mapped[UUID | None]
    # When the first batch may go, when the person chose a set time; none: right away.
    send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recipient_count: Mapped[int] = mapped_column(Integer, default=0)
    # Batches handed to the provider so far; the next batch's number is one more.
    batches: Mapped[int] = mapped_column(Integer, default=0)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class CampaignMessage(IdMixin, TimestampMixin, Base):
    """One recipient of a campaign: one message per contact per campaign, whatever the
    retries (unique). Its key for the provider is ``email-campaign:<campaign>:<contact>``.
    A message moves only forward: pending to sending or skipped, and sending back to
    pending (when the batch never reached the provider) or on to its outcome, and unknown
    to sent once the provider reports on it; a trigger keeps it so."""

    __tablename__ = "email_message"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["email_campaign.organization_id", "email_campaign.brand_id", "email_campaign.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
        ),
        UniqueConstraint("campaign_id", "contact_id"),
        # The target of its events' composite reference.
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status IN ('pending', 'skipped')) = (batch IS NULL)", name="sent_has_batch"
        ),
        CheckConstraint("(status = 'skipped') = (skip_reason IS NOT NULL)", name="skip_has_why"),
        CheckConstraint(f"variant IS NULL OR {_in('variant', VARIANTS)}", name="variant_valid"),
        # A contact's emails, for their timeline (mos.leads.timeline).
        Index("ix_email_message_contact", "contact_id", "created_at"),
        Index(
            "ix_email_message_open",
            "campaign_id",
            "status",
            "id",
            postgresql_where=text("status IN ('pending', 'sending')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    campaign_id: Mapped[UUID]
    contact_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    batch: Mapped[int | None] = mapped_column(Integer)
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(String(500))
    skip_reason: Mapped[str | None] = mapped_column(String(200))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Which subject line it carries when the campaign tests two; none otherwise.
    variant: Mapped[str | None] = mapped_column(String(1))


class TestSend(IdMixin, TimestampMixin, Base):
    """One copy of a campaign's email sent to the person who asked, at their own sign-in
    address, before the campaign goes to anyone (``email.test_send``, one gateway request
    each). The subject starts with "[Test]" and the text says it is a test. Its key for the
    provider is ``email-test:<id>``. Never sent again once it went or may have gone."""

    __test__ = False  # not a pytest class
    __tablename__ = "email_test_send"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["email_campaign.organization_id", "email_campaign.brand_id", "email_campaign.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        UniqueConstraint("organization_id", "idempotency_key"),
        CheckConstraint(_in("status", TEST_STATUSES), name="status_valid"),
        CheckConstraint(_in("variant", VARIANTS), name="variant_valid"),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(
            f"({_in('status', TEST_OPEN)}) = (finished_at IS NULL)", name="settled_has_time"
        ),
        Index("ix_email_test_send_campaign", "campaign_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    campaign_id: Mapped[UUID]
    # Which subject line it tests (b only when the campaign has a second one).
    variant: Mapped[str] = mapped_column(String(1), default="a")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    reason: Mapped[str | None] = mapped_column(String(1000))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    action_request_id: Mapped[UUID | None]
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def test_key(test_id: UUID) -> str:
    """A test send's key for the provider."""
    return f"email-test:{test_id}"


class MessageEvent(IdMixin, Base):
    """One thing that happened to a message (backlog 6.5.4): delivered, bounced or
    complained of (the provider's event, once per provider event id), or unsubscribed by
    its link (once per message). Append-only."""

    __tablename__ = "email_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["email_campaign.organization_id", "email_campaign.brand_id", "email_campaign.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "message_id"],
            ["email_message.organization_id", "email_message.brand_id", "email_message.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("message_id", "provider_event_id"),
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind_valid"),
        CheckConstraint(
            f"(kind = 'bounce') = (bounce_type IS NOT NULL)"
            f" AND (bounce_type IS NULL OR {_in('bounce_type', BOUNCE_TYPES)})",
            name="bounce_has_type",
        ),
        Index("ix_email_event_campaign", "campaign_id", "kind"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    campaign_id: Mapped[UUID]
    message_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(12))
    bounce_type: Mapped[str | None] = mapped_column(String(10))
    # The provider's event id; ``unsubscribe:<message>`` for our own link.
    provider_event_id: Mapped[str] = mapped_column(String(200))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    detail: Mapped[str | None] = mapped_column(String(300))


def message_key(campaign_id: UUID, contact_id: UUID) -> str:
    """The message's key for the provider: one per contact per campaign."""
    return f"email-campaign:{campaign_id}:{contact_id}"


def parse_key(key: str) -> tuple[UUID, UUID] | None:
    """The campaign and contact a message key names, or None when it is not one of ours."""
    prefix, _, rest = key.partition(":")
    campaign, _, contact = rest.partition(":")
    if prefix != "email-campaign":
        return None
    try:
        return UUID(campaign), UUID(contact)
    except ValueError:
        return None
