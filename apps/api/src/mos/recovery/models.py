"""Recovery rules and the messages they plan (backlog H.3.2, H.3.3).

- ``recovery_rule``: one per brand: up to three steps, each a delay after the checkout
  started (or after the step before), a channel and what it sends (an approved WhatsApp
  marketing template, or an approved email adaptation), quiet hours in the brand's time
  zone, and how long a checkout stays worth following up.
- ``recovery_message``: one per checkout and step, once (``idempotency_key``
  ``recovery:<checkout>:<step>``): planned, or skipped with the reason (no contact, no
  consent, recovered), and later sent through the Action Gateway.
"""

from datetime import datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

RULE_STATUSES = ("draft", "active", "paused")
CHANNELS = ("whatsapp", "email")
MESSAGE_STATUSES = ("planned", "skipped", "cancelled", "sending", "sent", "failed")
MAX_STEPS = 3


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class RecoveryRule(IdMixin, TimestampMixin, Base):
    __tablename__ = "recovery_rule"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id"),
        CheckConstraint(_in("status", RULE_STATUSES), name="status_valid"),
        CheckConstraint(f"jsonb_array_length(steps) BETWEEN 1 AND {MAX_STEPS}", name="steps_count"),
        CheckConstraint("follow_up_hours BETWEEN 1 AND 336", name="follow_up_range"),
        CheckConstraint("paused_reason IS NULL OR status = 'paused'", name="paused_why"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    # [{"delay_minutes": n, "channel": c, "template_id": id | null, "adaptation_id": id | null}]
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # No message between these local times (the window may cross midnight).
    quiet_start: Mapped[time] = mapped_column(Time)
    quiet_end: Mapped[time] = mapped_column(Time)
    # A checkout older than this is no longer followed up (and is marked expired).
    follow_up_hours: Mapped[int] = mapped_column(SmallInteger)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    activated_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the sender paused it (the person it sends as lost what it needs).
    paused_reason: Mapped[str | None] = mapped_column(String(300))


class RecoveryMessage(IdMixin, TimestampMixin, Base):
    __tablename__ = "recovery_message"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "checkout_id"],
            ["checkout.organization_id", "checkout.brand_id", "checkout.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "email_campaign_id"],
            ["email_campaign.organization_id", "email_campaign.brand_id", "email_campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "whatsapp_broadcast_id"],
            [
                "whatsapp_broadcast.organization_id",
                "whatsapp_broadcast.brand_id",
                "whatsapp_broadcast.id",
            ],
        ),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("checkout_id", "step"),
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_recovery_message_due", "brand_id", "status", "due_at"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status_valid"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint(f"step BETWEEN 0 AND {MAX_STEPS - 1}", name="step_range"),
        CheckConstraint(
            "(status IN ('skipped', 'cancelled', 'failed')) = (reason IS NOT NULL)",
            name="reason_given",
        ),
        # What went out went as one email campaign or one WhatsApp broadcast.
        CheckConstraint(
            "status NOT IN ('sending', 'sent') OR num_nonnulls(email_campaign_id, "
            "whatsapp_broadcast_id) = 1",
            name="sent_through",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    checkout_id: Mapped[UUID]
    step: Mapped[int] = mapped_column(SmallInteger)
    channel: Mapped[str] = mapped_column(String(10))
    contact_id: Mapped[UUID | None]
    # When it may go, after quiet hours.
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(60))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    rule_version: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The send it went in (mos.recovery.sending).
    email_campaign_id: Mapped[UUID | None]
    whatsapp_broadcast_id: Mapped[UUID | None]
