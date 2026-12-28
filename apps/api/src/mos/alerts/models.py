"""One alert for one person (growth backlog G.7.2)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin

KINDS = (
    "approval_waiting",
    "budget_limit",
    "competitor_change",
    "complaint_review",
    "summary",
    "lead_follow_up",
    "lead_call_booked",
)
MAX_TITLE = 120
MAX_BODY = 300


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Alert(IdMixin, Base):
    __tablename__ = "alert"
    __table_args__ = (
        # The same thing alerts a person once (constraint 10's spirit for in-app alerts).
        UniqueConstraint("user_id", "source_key"),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint("link_path LIKE '/%' AND link_path NOT LIKE '//%'", name="link_is_local"),
        Index("ix_alert_user_time", "user_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    brand_id: Mapped[UUID | None]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    body: Mapped[str] = mapped_column(String(MAX_BODY))
    # A path inside the app (``/o/<org>/b/<brand>/approvals``), never another site.
    link_path: Mapped[str] = mapped_column(String(300))
    source_key: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
