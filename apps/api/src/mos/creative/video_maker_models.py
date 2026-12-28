"""The video maker's tables (backlog 4.2.7).

``presenter``: a person who appears in the brand's videos. Either the brand's own model,
from up to five photos with a recorded consent (who ticked it, when, and the words they
agreed to), or a person the AI made from a description (its portrait is a generated asset).
"Starring You" (ADR-045): the brand's own model can be a member themselves
(``person_user_id``), with their own voice cloned from a recording that starts with the
consent they read aloud. An erased person keeps only the row: photos, recording and the
clone are gone.

``video_project``: one planned video: its plan (``storyboard``, see
``mos.creative.video_plan``), its length, the sizes it is cut to, the person, the product
picture and the music it uses, and how making it went. ``shots`` keeps, per shot, the
start picture made for it and the clip's video job, so a later size is cut from the same
clips without making anything again. ``make_count`` counts the makes (each is its own
workflow run).

``video_cut``: one size of a project, kept as versions of its own video asset.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

PRESENTER_KINDS = ("own_photos", "ai_made")
PRESENTER_STATUSES = ("active", "archived", "erased")
# drafting: the AI is writing the plan (mos.creative.video_director).
PROJECT_STATUSES = ("draft", "drafting", "making", "cutting", "ready", "failed")
OPEN_PROJECT = ("making", "cutting")
CUT_STATUSES = ("queued", "cutting", "ready", "failed")
FORMAT_IDS = ("shorts", "reel", "tiktok", "post", "linkedin", "square")
ACTOR_TYPES = ("user", "agent", "system")
MAX_PHOTOS = 5


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _version_fk(table: str, column: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "brand_id", column],
        ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
        name=f"fk_{table}_{column.removesuffix('_version_id')}_version",
    )


class Presenter(IdMixin, TimestampMixin, Base):
    __tablename__ = "presenter"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("kind", PRESENTER_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", PRESENTER_STATUSES), name="status_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint(
            "jsonb_typeof(photo_version_ids) = 'array' AND (status = 'erased' "
            f"OR jsonb_array_length(photo_version_ids) BETWEEN 1 AND {MAX_PHOTOS})",
            name="photos_valid",
        ),
        # An own voice is the member's own, from their recording and spoken consent.
        CheckConstraint(
            "voice_ref IS NULL OR (voice_provider IS NOT NULL AND person_user_id IS NOT NULL "
            "AND voice_sample_version_id IS NOT NULL AND voice_consent_at IS NOT NULL "
            "AND voice_consent_text IS NOT NULL)",
            name="voice_valid",
        ),
        CheckConstraint(
            "status <> 'erased' OR (erased_at IS NOT NULL AND voice_ref IS NULL "
            "AND voice_sample_version_id IS NULL AND jsonb_array_length(photo_version_ids) = 0)",
            name="erased_valid",
        ),
        ForeignKeyConstraint(["person_user_id"], ["app_user.id"], name="fk_presenter_person_user"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "voice_sample_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name="fk_presenter_voice_sample_version",
        ),
        Index(
            "uq_presenter_person",
            "brand_id",
            "person_user_id",
            unique=True,
            postgresql_where=text("person_user_id IS NOT NULL AND status <> 'erased'"),
        ),
        # The brand's own model is used only with their recorded consent.
        CheckConstraint(
            "kind <> 'own_photos' OR (consent_by IS NOT NULL AND consent_at IS NOT NULL "
            "AND consent_text IS NOT NULL)",
            name="own_photos_have_consent",
        ),
        ForeignKeyConstraint(["consent_by"], ["app_user.id"], name="fk_presenter_consent_by"),
        Index("ix_presenter_brand", "brand_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(10), default="active")
    description: Mapped[str | None] = mapped_column(String(600))
    # Asset versions of the brand (JPEG or PNG), first is the main portrait.
    photo_version_ids: Mapped[list[str]] = mapped_column(JSONB)
    consent_by: Mapped[UUID | None]
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_text: Mapped[str | None] = mapped_column(String(400))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    person_user_id: Mapped[UUID | None]
    voice_provider: Mapped[str | None] = mapped_column(String(20))
    voice_ref: Mapped[str | None] = mapped_column(String(100))
    voice_sample_version_id: Mapped[UUID | None]
    voice_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voice_consent_text: Mapped[str | None] = mapped_column(String(600))
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VideoProject(IdMixin, TimestampMixin, Base):
    __tablename__ = "video_project"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "presenter_id"],
            ["presenter.organization_id", "presenter.brand_id", "presenter.id"],
            name="fk_video_project_presenter",
        ),
        _version_fk("video_project", "product_version_id"),
        _version_fk("video_project", "music_version_id"),
        CheckConstraint(_in("status", PROJECT_STATUSES), name="status_valid"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint("target_seconds BETWEEN 6 AND 60", name="length_valid"),
        CheckConstraint(
            "jsonb_typeof(formats) = 'array' AND jsonb_array_length(formats) BETWEEN 1 AND 6",
            name="formats_valid",
        ),
        CheckConstraint("make_count >= 0", name="make_count_valid"),
        CheckConstraint("cost_nanos >= 0", name="cost_not_negative"),
        CheckConstraint("status <> 'failed' OR error_kind IS NOT NULL", name="failed_says_why"),
        Index("ix_video_project_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="draft")
    target_seconds: Mapped[int] = mapped_column(SmallInteger)
    formats: Mapped[list[str]] = mapped_column(JSONB)
    storyboard: Mapped[dict[str, Any]] = mapped_column(JSONB)
    presenter_id: Mapped[UUID | None]
    product_version_id: Mapped[UUID | None]
    music_version_id: Mapped[UUID | None]
    # Per shot ("hook", "scene:1", ..., "ending"): still_version_id, job_id, clip_version_id.
    shots: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    make_count: Mapped[int] = mapped_column(default=0)
    max_cost_nanos: Mapped[int | None] = mapped_column(BigInteger)
    cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(Text)
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    made_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The day it is meant to go out (a week planned from scripts, ADR-045).
    planned_for: Mapped[date | None] = mapped_column(Date)


class VideoCut(IdMixin, TimestampMixin, Base):
    __tablename__ = "video_cut"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "project_id"],
            ["video_project.organization_id", "video_project.brand_id", "video_project.id"],
            ondelete="CASCADE",
            name="fk_video_cut_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name="fk_video_cut_asset",
        ),
        _version_fk("video_cut", "asset_version_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "cover_asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name="fk_video_cut_cover_asset",
        ),
        _version_fk("video_cut", "cover_version_id"),
        CheckConstraint(
            "captions IS NULL OR jsonb_typeof(captions) = 'array'", name="captions_valid"
        ),
        UniqueConstraint("project_id", "format"),
        CheckConstraint(_in("format", FORMAT_IDS), name="format_valid"),
        CheckConstraint(_in("status", CUT_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status = 'ready') = (asset_version_id IS NOT NULL)", name="ready_names_version"
        ),
        CheckConstraint("status <> 'failed' OR error_kind IS NOT NULL", name="failed_says_why"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    project_id: Mapped[UUID]
    format: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="queued")
    asset_id: Mapped[UUID]
    asset_version_id: Mapped[UUID | None]
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Starring You part 2 (ADR-045): the cover picture (its own image asset, checked like
    # any file) and the caption cues of the spoken lines ({start, end, text}, seconds).
    cover_asset_id: Mapped[UUID | None]
    cover_version_id: Mapped[UUID | None]
    captions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
