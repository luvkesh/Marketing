"""Weekly marketing reviews (backlog H.5.1, H.5.2, H.5.4).

``marketing_review``: one per brand, week (Monday to Sunday in the brand's time zone) and
realm. ``facts`` are the numbers it found (each a ``MetricValue``), ``actions`` the top three
things to do, each naming the facts it rests on. One per week: when late data changes its
numbers it is made again in place (audited ``marketing_review.remade``, ``updated_at``).
"""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk


class MarketingReview(IdMixin, TimestampMixin, Base):
    __tablename__ = "marketing_review"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "week_start", "data_realm"),
        CheckConstraint("week_end = week_start + 6", name="whole_week"),
        CheckConstraint("extract(isodow from week_start) = 1", name="starts_monday"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(facts) = 'array'", name="facts_list"),
        CheckConstraint(
            "jsonb_typeof(actions) = 'array' AND jsonb_array_length(actions) <= 3",
            name="actions_top_three",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    week_start: Mapped[date] = mapped_column(Date)
    week_end: Mapped[date] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(20))
    facts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
