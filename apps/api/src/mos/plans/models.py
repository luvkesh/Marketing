"""``plan`` and ``organization_plan`` (backlog 9.2.2).

``plan`` is the platform's catalogue, not tenant data: the app reads it, only the platform
admin adds to it, and a plan never changes once made (a new price or limit is a new plan),
so an organization's history keeps meaning what it meant. A limit left empty is no limit.

``organization_plan`` is append-only: the newest row is the organization's plan; an
organization with none is on ``DEFAULT_PLAN``.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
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


class CreditEntry(IdMixin, Base):
    """The credit ledger (backlog 9.2.4), append-only. A ``grant`` adds credits (a plan's
    month, a pack, the trial, an operator's adjustment) that last until ``expires_at`` (none:
    they do not expire). A ``spend`` takes credits from one grant (``grant_id``); a spend that
    needs more than one grant has is written as several rows with the same ``key``."""

    __tablename__ = "credit_entry"
    __table_args__ = (
        CheckConstraint("kind IN ('grant', 'spend')", name="kind_known"),
        CheckConstraint("credits >= 1", name="credits_positive"),
        CheckConstraint(
            "(kind = 'grant') = (grant_id IS NULL) AND (kind = 'grant') = (source IS NOT NULL) "
            "AND (kind = 'spend') = (action IS NOT NULL)",
            name="kind_shape",
        ),
        CheckConstraint(
            "source IS NULL OR source IN ('plan', 'pack', 'trial', 'adjustment')",
            name="source_known",
        ),
        CheckConstraint("kind = 'grant' OR expires_at IS NULL", name="only_grants_expire"),
        # One grant per key, and one spend row per key and grant: asking again changes nothing.
        Index(
            "uq_credit_entry_grant_key",
            "organization_id",
            "key",
            unique=True,
            postgresql_where=text("kind = 'grant'"),
        ),
        Index(
            "uq_credit_entry_spend_key",
            "organization_id",
            "key",
            "grant_id",
            unique=True,
            postgresql_where=text("kind = 'spend'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(8))
    credits: Mapped[int] = mapped_column(Integer)
    # The idempotency key: what the grant or the spend is for.
    key: Mapped[str] = mapped_column(String(200))
    source: Mapped[str | None] = mapped_column(String(12))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action: Mapped[str | None] = mapped_column(String(40))
    grant_id: Mapped[UUID | None] = mapped_column(ForeignKey("credit_entry.id"))
    price_list_version: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(500))
    # A member's id, or the platform operator's email.
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlanRequest(IdMixin, Base):
    """A business asking for another plan from the price list (Plan & usage), until paying
    online is built (backlog 9.2.3). The platform operator sees it in the back office and
    puts the business on the plan, which closes it (``done``); the business may take it back
    (``withdrawn``). At most one is open per organization."""

    __tablename__ = "plan_request"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'done', 'withdrawn')", name="status_known"),
        CheckConstraint("billing IN ('monthly', 'yearly')", name="billing_known"),
        CheckConstraint("plan ~ '^[a-z][a-z0-9_]+$'", name="plan_format"),
        CheckConstraint("(status = 'open') = (closed_at IS NULL)", name="closed_has_time"),
        Index(
            "uq_plan_request_open",
            "organization_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    # The price list's plan key (``growth``), not a catalogue key: the operator sets the
    # newest version's plan.
    plan: Mapped[str] = mapped_column(String(40))
    price_list_version: Mapped[int] = mapped_column(Integer)
    # The plan the organization was on when it asked (a catalogue key).
    from_plan: Mapped[str] = mapped_column(String(40))
    billing: Mapped[str] = mapped_column(String(8))
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="open")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # A member's id, or the platform operator's email.
    closed_by: Mapped[str | None] = mapped_column(String(320))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
