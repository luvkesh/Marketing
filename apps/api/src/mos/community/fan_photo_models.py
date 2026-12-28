"""Fan Photos: a customer's own post about the brand, kept with the owner's permission to
reuse it, and the record of every step (asked, said yes, said no, changed their mind).

``fan_photo`` is one post (one link), its state and the photo in the brand's Files once the
owner said yes. ``fan_photo_event`` is the record: append-only (the app may only insert),
so what the owner was asked and the words they said yes with are never changed.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

PLATFORMS = ("instagram", "facebook", "tiktok", "youtube", "x", "threads", "other")
# person: someone pasted the post's link. instagram_tag / instagram_mention: found by the
# Instagram reader (photo tags, captions that @mention the account); part 2.
FOUND_BY = ("person", "instagram_tag", "instagram_mention")
# found: not asked yet. asked: a person sent the ask. agreed: the owner said yes (the photo
# may be used, once it is in Files). declined: the owner said no. withdrawn: the owner said
# yes, then changed their mind (the photo can no longer be used). dismissed: not worth asking.
STATUSES = ("found", "asked", "agreed", "declined", "withdrawn", "dismissed")
SCOPES = ("posts", "posts_and_ads")
EVENT_KINDS = (
    "added",
    "asked",
    "agreed",
    "declined",
    "withdrawn",
    "dismissed",
    "reopened",
    "photo_kept",
)
# Where the ask or the answer was: a comment on the post, a direct message, an email, in
# person (a signed form), or elsewhere.
VIA = ("comment", "message", "email", "in_person", "other")
REALMS = ("live", "demo", "test")
MAX_URL = 1_000
MAX_HANDLE = 100
MAX_CAPTION = 2_200
MAX_REQUEST = 2_000
MAX_WORDS = 2_000
MAX_TAG = 40


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class FanPhoto(IdMixin, TimestampMixin, Base):
    """One customer post that shows or names the brand. Its photo may be used only while
    ``status`` is ``agreed`` and the photo is in Files (``asset_id``) with the licence this
    module records; when the owner changes their mind the licence ends and the file is
    archived, so QA and the publishing engine stop every post that shows it."""

    __tablename__ = "fan_photo"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "post_url"),
        UniqueConstraint("asset_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
        ),
        CheckConstraint(_in("platform", PLATFORMS), name="platform_valid"),
        CheckConstraint(_in("found_by", FOUND_BY), name="found_by_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("scope", SCOPES), name="scope_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("post_url LIKE 'https://%'", name="post_https"),
        CheckConstraint("media_url IS NULL OR media_url LIKE 'https://%'", name="media_https"),
        # A photo is in Files only after the owner said yes.
        CheckConstraint(
            "asset_id IS NULL OR status IN ('agreed', 'withdrawn')", name="kept_after_yes"
        ),
        # An ask was sent (its words are kept) before anything was answered.
        CheckConstraint(
            "status IN ('found', 'dismissed') OR request IS NOT NULL", name="answer_after_ask"
        ),
        Index("ix_fan_photo_brand_status", "brand_id", "status", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(15))
    post_url: Mapped[str] = mapped_column(String(MAX_URL))
    # The platform's own id for the post, when a reader found it.
    post_ref: Mapped[str | None] = mapped_column(String(200))
    author_handle: Mapped[str] = mapped_column(String(MAX_HANDLE))
    caption: Mapped[str | None] = mapped_column(String(MAX_CAPTION))
    # A preview address from the platform, when a reader found it (never fetched by the web).
    media_url: Mapped[str | None] = mapped_column(String(MAX_URL))
    found_by: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10))
    # The words that say yes, asked for in the request (``#YesAeroSaver``).
    agree_tag: Mapped[str] = mapped_column(String(MAX_TAG))
    scope: Mapped[str] = mapped_column(String(15))
    # The ask as sent: what the owner says yes to.
    request: Mapped[str | None] = mapped_column(String(MAX_REQUEST))
    asset_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class FanPhotoEvent(IdMixin, Base):
    """One step in the record of a fan photo, kept as it was (the app may only insert)."""

    __tablename__ = "fan_photo_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "fan_photo_id"],
            ["fan_photo.organization_id", "fan_photo.brand_id", "fan_photo.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("kind", EVENT_KINDS), name="kind_valid"),
        CheckConstraint(f"via IS NULL OR {_in('via', VIA)}", name="via_valid"),
        CheckConstraint("proof_url IS NULL OR proof_url LIKE 'https://%'", name="proof_https"),
        # A yes is kept with the owner's own words and where they said it.
        CheckConstraint(
            "kind <> 'agreed' OR (words IS NOT NULL AND via IS NOT NULL)", name="yes_has_words"
        ),
        CheckConstraint("kind <> 'asked' OR words IS NOT NULL", name="ask_has_words"),
        Index("ix_fan_photo_event_photo", "fan_photo_id", "at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    fan_photo_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(12))
    # The ask as sent (asked), the owner's words (agreed, declined, withdrawn), or a note.
    words: Mapped[str | None] = mapped_column(String(MAX_WORDS))
    via: Mapped[str | None] = mapped_column(String(10))
    proof_url: Mapped[str | None] = mapped_column(String(MAX_URL))
    asset_id: Mapped[UUID | None]
    by_user: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
