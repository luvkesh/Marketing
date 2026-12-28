"""One approval digest for one person, brand, day and channel (backlog I.1.3), and the
WhatsApp number a person gave for their own notices (I.1.4)."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, brand_fk

CHANNELS = ("email", "whatsapp")
# queued: the gateway allowed it and the send step has not run. sent: the provider took
# it. failed: refused, nothing went. unknown: the answer was lost; never sent again.
# skipped: nothing was left to decide, or the person may no longer decide, when it was due.
STATUSES = ("queued", "sent", "failed", "unknown", "skipped")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ApprovalDigest(IdMixin, Base):
    __tablename__ = "approval_digest"
    __table_args__ = (
        brand_fk(),
        # One digest per person, brand, day and channel (constraint 10).
        UniqueConstraint("brand_id", "user_id", "day", "channel"),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            "jsonb_typeof(approval_ids) = 'array' AND jsonb_array_length(approval_ids) >= 1",
            name="approval_ids_list",
        ),
        Index("ix_approval_digest_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The day it is for, in the time zone of the schedule that asked for it.
    day: Mapped[date] = mapped_column(Date)
    channel: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    # Every approval that waited for the person when it was made. The words are in the
    # action request's payload; the person's address is stored nowhere here.
    approval_ids: Mapped[list[Any]] = mapped_column(JSONB)
    request_count: Mapped[int] = mapped_column(Integer)
    action_request_id: Mapped[UUID]
    reason: Mapped[str | None] = mapped_column(String(500))
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NoticePhone(IdMixin, Base):
    """The WhatsApp number a member of the team gave for their own notices from the
    product, with when they agreed to get them there. One per person and organization;
    removing it is deleting the row. It is the person's own number, entered by them while
    signed in; it is never shown whole again and never written to the audit log."""

    __tablename__ = "notice_phone"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id"),
        CheckConstraint("phone ~ '^\\+[1-9][0-9]{7,14}$'", name="phone_e164"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    phone: Mapped[str] = mapped_column(String(16))
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DailyGrowNotice(IdMixin, Base):
    """One morning email of The Daily Grow for one person, brand and day: the gateway
    request that allowed it and how the send ended. The words are in the request's payload;
    the person's address is stored nowhere here."""

    __tablename__ = "daily_grow_notice"
    __table_args__ = (
        brand_fk(),
        # One a day per person and brand (constraint 10).
        UniqueConstraint("brand_id", "user_id", "day"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        Index("ix_daily_grow_notice_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The morning it is for, in the brand's time zone; its numbers are the day before's.
    day: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    action_request_id: Mapped[UUID]
    reason: Mapped[str | None] = mapped_column(String(500))
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
