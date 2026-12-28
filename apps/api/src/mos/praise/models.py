"""Praise Posts: what it stores (backlog RM.2).

``praise_quote``: one per review, made only once its writer has said yes. Google's own
guidance (read 2026-12-28) is that a review belongs to the person who wrote it, and using it
in ads, on a website or in print needs their permission: ``permission_how`` and
``permission_note`` record how that yes was given, and who recorded it. The quote keeps the
exact words chosen (a part of the review, never reworded), how the writer is named (full
name, first name and initial, or no name), whether it is on the wall, and the latest picture
made of it. Withdrawn when the writer changes their mind: it leaves the wall at once and is
never made into a picture again; the row is kept as the record.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

STATUSES: Final = ("allowed", "withdrawn")
NAME_STYLES: Final = ("full", "first_initial", "anonymous")
PERMISSION_HOW: Final = ("review_reply", "message", "in_person", "other")
STYLES: Final = ("night", "paper", "sky", "leaf")
MAX_EXCERPT: Final = 280
MIN_EXCERPT: Final = 12


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class PraiseQuote(IdMixin, TimestampMixin, Base):
    __tablename__ = "praise_quote"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "review_id"],
            ["review.organization_id", "review.brand_id", "review.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "picture_asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
        ),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("review_id"),
        Index("ix_praise_quote_brand", "brand_id", "status", "on_wall"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("name_style", NAME_STYLES), name="name_style_valid"),
        CheckConstraint(_in("permission_how", PERMISSION_HOW), name="permission_how_valid"),
        CheckConstraint(_in("style", STYLES), name="style_valid"),
        CheckConstraint(
            f"char_length(excerpt) BETWEEN {MIN_EXCERPT} AND {MAX_EXCERPT}", name="excerpt_length"
        ),
        CheckConstraint("rating BETWEEN 4 AND 5", name="good_reviews_only"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(status = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="withdrawn_when"
        ),
        CheckConstraint("status = 'allowed' OR NOT on_wall", name="withdrawn_off_wall"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    review_id: Mapped[UUID]
    # Copied from the review, so the wall needs nothing else from it.
    rating: Mapped[int] = mapped_column(SmallInteger)
    channel: Mapped[str] = mapped_column(String(40))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10))
    # A part of the review's own words, exactly as written.
    excerpt: Mapped[str] = mapped_column(String(MAX_EXCERPT))
    name_style: Mapped[str] = mapped_column(String(20))
    shown_name: Mapped[str | None] = mapped_column(String(200))
    permission_how: Mapped[str] = mapped_column(String(20))
    permission_note: Mapped[str] = mapped_column(String(500))
    recorded_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    on_wall: Mapped[bool] = mapped_column(Boolean)
    style: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer, default=1)
    picture_asset_id: Mapped[UUID | None]
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10))
