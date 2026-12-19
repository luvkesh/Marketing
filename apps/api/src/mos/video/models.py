"""Video plans (backlog H.8.2): a 9:16 video planned in code from one of the brand's
published posts: scenes from its licensed images, captions from its approved copy kept above
the bottom 35%, the brand's logo, and no music. Inserted once; rendering (H.8.3) will move
its status."""

from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

STATUSES = ("planned",)


class VideoPlan(IdMixin, TimestampMixin, Base):
    __tablename__ = "video_plan"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name="fk_video_plan_publication",
        ),
        CheckConstraint("seconds BETWEEN 6 AND 30", name="ad_length"),
        CheckConstraint("status IN ('planned')", name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(plan) = 'object'", name="plan_object"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    publication_id: Mapped[UUID]
    adaptation_id: Mapped[UUID]
    method: Mapped[str] = mapped_column(String(20))
    seconds: Mapped[int] = mapped_column(Integer)
    # canvas, scenes (image, crop, caption, timing), logo, audio: ``planner.plan``.
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
