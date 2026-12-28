"""Review Magnet: what it stores (backlog RM.1).

- ``review_ask_rule``: one per brand: the channel and what it sends (an approved WhatsApp
  template, or an approved email adaptation, that carries the brand's own review link), how
  long after an order it goes, quiet hours in the brand's time zone, and how many days must
  pass before the same person is asked again. It has no audience: every customer whose
  order arrives is treated the same way (Google forbids asking only happy customers).
- ``review_ask``: one per order, once (``idempotency_key`` ``review-ask:<order>``):
  planned, or skipped with the reason (no customer, no contact, no consent, asked
  recently), and later sent through the Action Gateway as one email campaign or one
  WhatsApp broadcast, whose message for that contact it takes its outcome from.
"""

from datetime import datetime, time
from typing import Any, Final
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

RULE_STATUSES: Final = ("draft", "active", "paused")
CHANNELS: Final = ("whatsapp", "email")
ASK_STATUSES: Final = ("planned", "skipped", "cancelled", "sending", "sent", "failed")
MAX_LINK: Final = 500


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ReviewAskRule(IdMixin, TimestampMixin, Base):
    __tablename__ = "review_ask_rule"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id"),
        CheckConstraint(_in("status", RULE_STATUSES), name="status_valid"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint("delay_hours BETWEEN 1 AND 1440", name="delay_range"),
        CheckConstraint("gap_days BETWEEN 0 AND 365", name="gap_range"),
        CheckConstraint("review_link ~ '^https://'", name="link_https"),
        CheckConstraint("paused_reason IS NULL OR status = 'paused'", name="paused_why"),
        CheckConstraint("status = 'draft' OR starts_from IS NOT NULL", name="started"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    # {"template_id"} or {"adaptation_id", "account_id", "from_local", "from_name"}.
    message: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The brand's own "write a review" address, from its Google Business Profile.
    review_link: Mapped[str] = mapped_column(String(MAX_LINK))
    # How long after the order the ask goes (a stay or trip may come later than its booking).
    delay_hours: Mapped[int] = mapped_column(SmallInteger)
    quiet_start: Mapped[time] = mapped_column(Time)
    quiet_end: Mapped[time] = mapped_column(Time)
    # The same person is not asked again within this many days (0: once per order).
    gap_days: Mapped[int] = mapped_column(SmallInteger)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    activated_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When it was first turned on: orders from then on are asked about, none before.
    starts_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_reason: Mapped[str | None] = mapped_column(String(300))


class ReviewAsk(IdMixin, TimestampMixin, Base):
    __tablename__ = "review_ask"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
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
        UniqueConstraint("order_id"),
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_review_ask_due", "brand_id", "status", "due_at"),
        Index("ix_review_ask_contact", "brand_id", "contact_id", "due_at"),
        CheckConstraint(_in("status", ASK_STATUSES), name="status_valid"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(status IN ('skipped', 'cancelled', 'failed')) = (reason IS NOT NULL)",
            name="reason_given",
        ),
        CheckConstraint(
            "status NOT IN ('planned', 'sending', 'sent') OR contact_id IS NOT NULL",
            name="sent_to_a_contact",
        ),
        CheckConstraint(
            "status NOT IN ('sending', 'sent') OR num_nonnulls(email_campaign_id, "
            "whatsapp_broadcast_id) = 1",
            name="sent_through",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    order_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(10))
    contact_id: Mapped[UUID | None]
    # When it may go: the order's time plus the delay, after quiet hours.
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(60))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    rule_version: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_campaign_id: Mapped[UUID | None]
    whatsapp_broadcast_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
