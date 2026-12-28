"""Lead Hunter part 3: booking a call with a lead.

A brand sets when it takes calls (``booking_setting``: days and hours in the brand's time
zone, how long a call is, the gap between calls, how far ahead and how soon). A team member
copies a lead's booking link and sends it in a reply; the lead opens the public booking page,
picks a free time and leaves how to reach them. The call is kept as a ``lead_booking`` and
the lead moves to "Call booked". Putting the call on Google Calendar comes later, through
the Action Gateway (backlog L.3.2).
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

CALL_MINUTES = (15, 20, 30, 45, 60)
GAP_MINUTES = (0, 5, 10, 15, 30)
MAX_DAYS_AHEAD = 30
MAX_NOTICE_HOURS = 72
MAX_TITLE = 120
MAX_WHERE = 300
MAX_NAME = 200
MAX_EMAIL = 254
MAX_PHONE = 20
MAX_BOOKING_NOTE = 500
BOOKING_STATUSES = ("booked", "cancelled")
# Who booked: the lead on the public page, or a team member for them.
BOOKED_VIA = ("page", "team")


class BookingSetting(TimestampMixin, Base):
    """When one brand takes calls. ``hours`` maps ISO weekdays ("1" Monday to "7" Sunday)
    to a list of ``["HH:MM", "HH:MM"]`` spans in the brand's time zone."""

    __tablename__ = "booking_setting"
    __table_args__ = (
        brand_fk(),
        CheckConstraint(
            f"call_minutes IN ({', '.join(str(m) for m in CALL_MINUTES)})", name="call_valid"
        ),
        CheckConstraint(
            f"gap_minutes IN ({', '.join(str(m) for m in GAP_MINUTES)})", name="gap_valid"
        ),
        CheckConstraint(f"days_ahead BETWEEN 1 AND {MAX_DAYS_AHEAD}", name="days_valid"),
        CheckConstraint(f"notice_hours BETWEEN 0 AND {MAX_NOTICE_HOURS}", name="notice_valid"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(primary_key=True)
    taking: Mapped[bool] = mapped_column(Boolean)
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    # How the call happens, as the lead sees it ("We call you on WhatsApp").
    where: Mapped[str] = mapped_column(String(MAX_WHERE))
    call_minutes: Mapped[int] = mapped_column(Integer)
    gap_minutes: Mapped[int] = mapped_column(Integer)
    days_ahead: Mapped[int] = mapped_column(Integer)
    notice_hours: Mapped[int] = mapped_column(Integer)
    hours: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


class LeadBooking(IdMixin, TimestampMixin, Base):
    """One call booked with a lead. Two booked calls of a brand never start at the same
    time (unique index), so two people pressing the same time get one call."""

    __tablename__ = "lead_booking"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "lead_id"],
            ["lead.organization_id", "lead.brand_id", "lead.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"status IN ({', '.join(repr(s) for s in BOOKING_STATUSES)})", name="status_valid"
        ),
        CheckConstraint(f"via IN ({', '.join(repr(s) for s in BOOKED_VIA)})", name="via_valid"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="reachable"),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancel_has_time"
        ),
        CheckConstraint("(via = 'team') = (booked_by IS NOT NULL)", name="team_has_person"),
        Index(
            "ux_lead_booking_start",
            "brand_id",
            "starts_at",
            unique=True,
            postgresql_where=sql_text("status = 'booked'"),
        ),
        Index("ix_lead_booking_lead", "lead_id", sql_text("starts_at DESC")),
        UniqueConstraint("organization_id", "brand_id", "id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    lead_id: Mapped[UUID]
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    via: Mapped[str] = mapped_column(String(10))
    booked_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # How to reach them for the call, as they typed it on the page.
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    email: Mapped[str | None] = mapped_column(String(MAX_EMAIL))
    phone: Mapped[str | None] = mapped_column(String(MAX_PHONE))
    note: Mapped[str | None] = mapped_column(String(MAX_BOOKING_NOTE))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(MAX_BOOKING_NOTE))
    data_realm: Mapped[str] = mapped_column(String(10))
