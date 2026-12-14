from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

JOURNEY_STAGES = ("awareness", "consideration", "conversion", "retention", "advocacy")


class AudienceSegment(IdMixin, TimestampMixin, Base):
    __tablename__ = "audience_segment"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "name"),
        # Lets other tables link a segment of the same organization (opportunities).
        UniqueConstraint("organization_id", "id"),
        CheckConstraint(
            f"journey_stage IS NULL OR journey_stage IN {JOURNEY_STAGES}", name="journey_stage"
        ),
        CheckConstraint("status IN ('confirmed', 'ai_proposed', 'archived')", name="status"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    journey_stage: Mapped[str | None] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(40), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="confirmed")
