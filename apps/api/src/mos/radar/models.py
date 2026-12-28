"""What Spark Radar stores (DATABASE_SCHEMA.md "Spark Radar").

- ``radar_account``: a public account the brand watches, once per platform and handle: a
  person added it, or it came from the brand's creators or competitors. Paused, never lost.
- ``radar_video``: one public video of a watched account as the platform returned it at the
  last read (counts None where it returned none, never 0), with its lift worked out in code
  (``spark-lift@1``) and, for a standout, what was different about it (``spark-why@1``).
  Text a platform asks to refresh is deleted when it is older than the platform allows
  (``mos.connectors.radar.TEXT_KEPT_DAYS``).
- ``radar_hook``: an opening line a person saved to build their own videos on, with its
  reusable pattern, and the video it came from while that video is kept.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

PLATFORMS: Final = ("instagram", "youtube")
SOURCES: Final = ("person", "creator", "competitor")
ACCOUNT_STATUSES: Final = ("active", "paused")
KINDS: Final = ("reel", "short", "long", "video")
VIDEO_STATUSES: Final = ("new", "kept", "dismissed")
MAX_HOOK: Final = 80  # the video maker's opening words (VideoPlanForMeIn.hook_words)
MAX_ACCOUNTS: Final = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class RadarAccount(IdMixin, TimestampMixin, Base):
    __tablename__ = "radar_account"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "platform", "handle"),
        CheckConstraint(_in("platform", PLATFORMS), name="platform_valid"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(_in("status", ACCOUNT_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("followers IS NULL OR followers >= 0", name="followers_not_negative"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(20))
    # The public handle, lower case, without the @.
    handle: Mapped[str] = mapped_column(String(100))
    display_name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(10), default="active")
    followers: Mapped[int | None] = mapped_column(BigInteger)
    reads: Mapped[int] = mapped_column(Integer, default=0)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When a read was asked of the connector worker and has not finished (live accounts).
    read_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the last read returned nothing, in plain words; None after a good read.
    read_problem: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class RadarVideo(IdMixin, TimestampMixin, Base):
    __tablename__ = "radar_video"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("account_id", "external_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "account_id"],
            ["radar_account.organization_id", "radar_account.brand_id", "radar_account.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("status", VIDEO_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(views IS NULL OR views >= 0) AND (likes IS NULL OR likes >= 0) AND"
            " (comments IS NULL OR comments >= 0) AND (duration_seconds IS NULL OR"
            " duration_seconds >= 0)",
            name="counts_not_negative",
        ),
        CheckConstraint("lift IS NULL OR lift >= 0", name="lift_not_negative"),
        CheckConstraint("(lift IS NULL) <> (lift_reason IS NULL)", name="lift_or_reason"),
        CheckConstraint("NOT standout OR lift IS NOT NULL", name="standout_has_lift"),
        Index("ix_radar_video_brand_standout", "brand_id", "standout", "lift"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    account_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))
    permalink: Mapped[str | None] = mapped_column(String(500))
    thumbnail_url: Mapped[str | None] = mapped_column(String(2000))
    opening_line: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    views: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lift: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    baseline_views: Mapped[int | None] = mapped_column(BigInteger)
    lift_reason: Mapped[str | None] = mapped_column(String(200))
    lift_rule: Mapped[str] = mapped_column(String(40))
    standout: Mapped[bool] = mapped_column(Boolean, default=False)
    # [{"trait", "text"}] from ``spark-why@1``; empty for an everyday video.
    why: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(10), default="new")
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class RadarHook(IdMixin, TimestampMixin, Base):
    __tablename__ = "radar_hook"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "text"),
        ForeignKeyConstraint(["video_id"], ["radar_video.id"], ondelete="SET NULL"),
        CheckConstraint(f"char_length(text) BETWEEN 3 AND {MAX_HOOK}", name="text_length"),
        CheckConstraint("uses >= 0", name="uses_not_negative"),
        Index("ix_radar_hook_brand_created", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    text: Mapped[str] = mapped_column(String(MAX_HOOK))
    pattern: Mapped[str] = mapped_column(String(MAX_HOOK))
    pattern_rule: Mapped[str] = mapped_column(String(40))
    video_id: Mapped[UUID | None]
    # Where the line came from, in words that stay when the video is deleted.
    came_from: Mapped[str] = mapped_column(String(200))
    uses: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
