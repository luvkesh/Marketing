"""``plan`` and ``organization_plan`` (backlog 9.2.2).

``plan`` is the platform's catalogue, not tenant data: the app reads it, only the platform
admin adds to it, and a plan never changes once made (a new price or limit is a new plan),
so an organization's history keeps meaning what it meant. A limit left empty is no limit.

``organization_plan`` is append-only: the newest row is the organization's plan; an
organization with none is on ``DEFAULT_PLAN``.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin

DEFAULT_PLAN = "unlimited"
LIMITS = ("seats", "brands", "ai_spend_month_minor", "posts_month")


class Plan(Base):
    __tablename__ = "plan"
    __table_args__ = (
        CheckConstraint("key ~ '^[a-z][a-z0-9_]+$'", name="key_format"),
        CheckConstraint("seats IS NULL OR seats >= 1", name="seats_positive"),
        CheckConstraint("brands IS NULL OR brands >= 1", name="brands_positive"),
        CheckConstraint(
            "ai_spend_month_minor IS NULL OR ai_spend_month_minor >= 0", name="ai_spend_positive"
        ),
        CheckConstraint("posts_month IS NULL OR posts_month >= 0", name="posts_positive"),
        CheckConstraint("ai_currency ~ '^[A-Z]{3}$'", name="currency_format"),
    )

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    seats: Mapped[int | None] = mapped_column(Integer)
    brands: Mapped[int | None] = mapped_column(Integer)
    # Model and media spend per UTC month, in minor units of the price tables' currency.
    ai_spend_month_minor: Mapped[int | None] = mapped_column(BigInteger)
    ai_currency: Mapped[str] = mapped_column(String(3), default="USD")
    # Posts asked to go out by API in one UTC month (live accounts only).
    posts_month: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrganizationPlan(IdMixin, Base):
    __tablename__ = "organization_plan"

    organization_id: Mapped[UUID] = mapped_column(index=True)
    plan_key: Mapped[str] = mapped_column(ForeignKey("plan.key"))
    reason: Mapped[str] = mapped_column(String(500))
    # The platform operator (their email), as on org.suspended.
    set_by: Mapped[str] = mapped_column(String(320))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
