"""``academy_progress``: a lesson or explainer video one person marked as finished."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin


class AcademyProgress(IdMixin, TimestampMixin, Base):
    __tablename__ = "academy_progress"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", "item"),)

    organization_id: Mapped[UUID] = mapped_column(index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    # A lesson id from course.yaml, or "video:<id>" for an explainer video.
    item: Mapped[str] = mapped_column(String(120))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
