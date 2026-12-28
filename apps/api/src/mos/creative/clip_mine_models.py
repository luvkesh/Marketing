"""Clip Mine's tables (owner 2026-12-28: one long video becomes about ten short clips).

``clip_source``: one long video the business uploaded (a talk, a podcast, a webinar) with
the person's statement that the business made it or may cut and post it (who ticked it,
when and the words), what they asked for (how many clips, how long, the language, fill or
fit), the words heard in it with their times (``words``: ``[text, start ms, end ms]``) and
how finding and cutting went. The file is kept under its own key and is never served: only
the clips cut from it are.

``mined_clip``: one moment of a source: its times, its opening line and title, why it was
picked, where the vertical frame sits, and the clip's video asset once cut.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# uploading: waiting for the file; checking: its type, length and a malware scan;
# listening: words being heard; finding: the moments being picked; cutting; ready; failed.
SOURCE_STATUSES = ("uploading", "checking", "listening", "finding", "cutting", "ready", "failed")
OPEN_SOURCE = ("checking", "listening", "finding", "cutting")
CLIP_STATUSES = ("queued", "cutting", "ready", "failed", "dropped")
LENGTHS = ("short", "medium", "long")
FRAMES = ("fill", "fit")
PICKERS = ("ai", "rules")
ACTOR_TYPES = ("user", "agent", "system")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ClipSource(IdMixin, TimestampMixin, Base):
    __tablename__ = "clip_source"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("source_storage_key"),
        CheckConstraint(_in("status", SOURCE_STATUSES), name="status_valid"),
        CheckConstraint(_in("clip_length", LENGTHS), name="length_valid"),
        CheckConstraint(_in("frame", FRAMES), name="frame_valid"),
        CheckConstraint(f"picked_by IS NULL OR {_in('picked_by', PICKERS)}", name="picker_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint("clip_count BETWEEN 1 AND 15", name="count_valid"),
        CheckConstraint("size_bytes > 0", name="size_valid"),
        CheckConstraint("cost_nanos >= 0", name="cost_not_negative"),
        CheckConstraint("run_count >= 0", name="run_count_valid"),
        # Only a video the business made or may use is cut (owner 2026-12-28).
        CheckConstraint(
            "rights_by IS NOT NULL AND rights_at IS NOT NULL AND rights_text IS NOT NULL",
            name="rights_recorded",
        ),
        CheckConstraint("status <> 'failed' OR error_kind IS NOT NULL", name="failed_says_why"),
        ForeignKeyConstraint(["rights_by"], ["app_user.id"], name="fk_clip_source_rights_by"),
        Index("ix_clip_source_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="uploading")
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    source_storage_key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    scan_status: Mapped[str | None] = mapped_column(String(20))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    rights_by: Mapped[UUID]
    rights_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rights_text: Mapped[str] = mapped_column(String(400))
    language: Mapped[str] = mapped_column(String(10), default="auto")
    heard_language: Mapped[str | None] = mapped_column(String(10))
    clip_length: Mapped[str] = mapped_column(String(10), default="medium")
    clip_count: Mapped[int] = mapped_column(SmallInteger, default=10)
    frame: Mapped[str] = mapped_column(String(10), default="fill")
    captions: Mapped[bool] = mapped_column(Boolean, default=True)
    transcript_job: Mapped[str | None] = mapped_column(String(200))
    words: Mapped[list[Any] | None] = mapped_column(JSONB)
    picked_by: Mapped[str | None] = mapped_column(String(10))
    run_count: Mapped[int] = mapped_column(default=0)
    cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(Text)
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MinedClip(IdMixin, TimestampMixin, Base):
    __tablename__ = "mined_clip"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            ["clip_source.organization_id", "clip_source.brand_id", "clip_source.id"],
            ondelete="CASCADE",
            name="fk_mined_clip_source",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name="fk_mined_clip_asset",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name="fk_mined_clip_version",
        ),
        UniqueConstraint("source_id", "position"),
        CheckConstraint(_in("status", CLIP_STATUSES), name="status_valid"),
        CheckConstraint("start_ms >= 0 AND end_ms > start_ms", name="times_valid"),
        CheckConstraint("focus BETWEEN 0 AND 100", name="focus_valid"),
        CheckConstraint("score BETWEEN 1 AND 100", name="score_valid"),
        CheckConstraint("cut_count >= 0", name="cut_count_valid"),
        CheckConstraint(
            "(status = 'ready') = (asset_version_id IS NOT NULL)", name="ready_names_version"
        ),
        CheckConstraint("status <> 'failed' OR error_kind IS NOT NULL", name="failed_says_why"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source_id: Mapped[UUID]
    position: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10), default="queued")
    start_ms: Mapped[int] = mapped_column(BigInteger)
    end_ms: Mapped[int] = mapped_column(BigInteger)
    hook: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(200))
    why: Mapped[str] = mapped_column(String(400), default="")
    score: Mapped[int] = mapped_column(SmallInteger)
    focus: Mapped[int] = mapped_column(SmallInteger, default=50)
    frame: Mapped[str | None] = mapped_column(String(10))
    asset_id: Mapped[UUID | None]
    asset_version_id: Mapped[UUID | None]
    cut_count: Mapped[int] = mapped_column(default=0)
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(Text)
