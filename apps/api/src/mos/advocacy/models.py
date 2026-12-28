"""Team Megaphone: staff share the business's approved posts from their own accounts.

- ``share_member``: a member who chose to take part, per organization. Joining is the
  member's own act (no one can join for someone else), and so is leaving; a member who left
  gets no new links, and the links they already shared keep working.
- ``share_pack``: one approved post offered to the team to share: the approved channel
  adaptation it comes from, the words suggested (each person may change them before
  posting), and the page of the business's own the shared link leads to. Closed, never
  deleted, when it should no longer be offered.
- ``share_link``: a member's own tracked link for one pack (``tracked_link``, placement
  ``staff``), made when that member asks for it, so clicks are counted per person.
- ``share_tap_day``: how often a member opened a platform's own share screen (or copied
  the words) for a pack, per UTC day and channel. Opening is not posting: the person posts
  from their own account, or not, and we never learn which.
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

MEMBER_STATUSES = ("joined", "left")
PACK_STATUSES = ("active", "closed")
# Where a member can share from: the platforms whose own share screens take a link or words
# (docs read 2026-12-28, see the module README), the phone's share sheet, or copying the
# words to paste anywhere (Instagram and LinkedIn take no words from outside).
CHANNELS = (
    "whatsapp",
    "x",
    "threads",
    "telegram",
    "bluesky",
    "facebook",
    "linkedin",
    "instagram",
    "phone",
    "copy",
)
MAX_TITLE = 120
MAX_MESSAGE = 1500


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ShareMember(TimestampMixin, Base):
    __tablename__ = "share_member"
    __table_args__ = (
        CheckConstraint(_in("status", MEMBER_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'left') = (left_at IS NOT NULL)", name="left_has_time"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(10))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SharePack(IdMixin, TimestampMixin, Base):
    __tablename__ = "share_pack"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        CheckConstraint(_in("status", PACK_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("url LIKE 'https://%'", name="url_https"),
        CheckConstraint("length(title) > 0", name="title_given"),
        CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="closed_has_time"),
        # One open offer per approved post.
        Index(
            "uq_share_pack_active",
            "adaptation_id",
            unique=True,
            postgresql_where="status = 'active'",
        ),
        Index("ix_share_pack_brand", "brand_id", "status", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    adaptation_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    # Words suggested; each person may change them before posting.
    message: Mapped[str] = mapped_column(Text)
    # The business's own page the shared links lead to (HTTPS, as tracked links).
    url: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(10), default="active")
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class ShareLink(IdMixin, Base):
    __tablename__ = "share_link"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("pack_id", "user_id"),
        UniqueConstraint("organization_id", "tracked_link_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "pack_id"],
            ["share_pack.organization_id", "share_pack.brand_id", "share_pack.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "tracked_link_id"],
            ["tracked_link.organization_id", "tracked_link.brand_id", "tracked_link.id"],
        ),
        Index("ix_share_link_user", "brand_id", "user_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    pack_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    tracked_link_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ShareTapDay(Base):
    __tablename__ = "share_tap_day"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "pack_id"],
            ["share_pack.organization_id", "share_pack.brand_id", "share_pack.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),
        CheckConstraint("taps >= 1", name="taps_counted"),
        Index("ix_share_tap_day_brand", "brand_id", "day"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    pack_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    channel: Mapped[str] = mapped_column(String(12), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    taps: Mapped[int] = mapped_column(Integer)
