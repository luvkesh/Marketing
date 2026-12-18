"""What competitor watch stores (backlog EG.1; DATABASE_SCHEMA.md).

- ``competitor_watch``: one thing watched about one of the brand's competitors: a public
  page (``page``, its prices and text), its Instagram professional account (``instagram``,
  its counts through Business Discovery) or an ad a person found in a public ad library and
  pasted (``ad_link``). Paused, never deleted.
- ``competitor_snapshot``: one reading of a watch: a hash of what was read, the prices found
  in code (currency + integer minor units), the account's counts. A live page is read through
  a research capture (robots.txt, public addresses only), so the snapshot waits for it.
- ``competitor_change``: what moved between two snapshots of a watch, found in code: a price
  up or down, the page's text changed, a new ad link, followers or posts moving. A person
  keeps it or dismisses it.
"""

from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

WATCH_KINDS: Final = ("page", "instagram", "ad_link")
WATCH_STATUSES: Final = ("active", "paused")
SNAPSHOT_STATUSES: Final = ("reading", "read", "failed")
CHANGE_KINDS: Final = (
    "price_up",
    "price_down",
    "price_new",
    "price_gone",
    "text_changed",
    "new_ad",
    "followers_moved",
    "new_posts",
)
CHANGE_STATUSES: Final = ("new", "kept", "dismissed")
MAX_WATCHES_PER_COMPETITOR: Final = 20


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CompetitorWatch(IdMixin, TimestampMixin, Base):
    __tablename__ = "competitor_watch"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("competitor_id", "kind", "target"),
        ForeignKeyConstraint(["competitor_id"], ["competitor.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["created_by"], ["app_user.id"]),
        CheckConstraint(_in("kind", WATCH_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", WATCH_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_competitor_watch_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    competitor_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(12))
    # A page URL, an Instagram username or an ad library link, as checked in code.
    target: Mapped[str] = mapped_column(String(2000))
    label: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10), default="active")
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID]
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CompetitorSnapshot(IdMixin, TimestampMixin, Base):
    __tablename__ = "competitor_snapshot"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "watch_id"],
            [
                "competitor_watch.organization_id",
                "competitor_watch.brand_id",
                "competitor_watch.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["capture_id"], ["research_capture.id"]),
        CheckConstraint(_in("status", SNAPSHOT_STATUSES), name="status_valid"),
        CheckConstraint(
            "status <> 'read' OR (content_hash IS NOT NULL AND read_at IS NOT NULL)",
            name="read_has_content",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_competitor_snapshot_watch", "watch_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    watch_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10))
    # A live page waits for its research capture (robots.txt and addresses checked there).
    capture_id: Mapped[UUID | None]
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(String(300))
    # [{"currency": "INR", "amount_minor": 499900, "context": "Delhi to Goa from"}]
    prices: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # {"followers_count": 12000, "media_count": 340}; a count the platform did not give is
    # left out (missing is not zero).
    counts: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    # A short excerpt of the text read, to show what changed.
    excerpt: Mapped[str | None] = mapped_column(String(2000))
    reason: Mapped[str | None] = mapped_column(String(200))
    data_realm: Mapped[str] = mapped_column(String(10))


class CompetitorChange(IdMixin, TimestampMixin, Base):
    __tablename__ = "competitor_change"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("after_snapshot_id", "kind", "key"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "watch_id"],
            [
                "competitor_watch.organization_id",
                "competitor_watch.brand_id",
                "competitor_watch.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "before_snapshot_id"],
            [
                "competitor_snapshot.organization_id",
                "competitor_snapshot.brand_id",
                "competitor_snapshot.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "after_snapshot_id"],
            [
                "competitor_snapshot.organization_id",
                "competitor_snapshot.brand_id",
                "competitor_snapshot.id",
            ],
        ),
        ForeignKeyConstraint(["decided_by"], ["app_user.id"]),
        CheckConstraint(_in("kind", CHANGE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", CHANGE_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'new') = (decided_by IS NULL)", name="decision_has_person"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_competitor_change_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    watch_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    # What it is about within the snapshot (a price's currency and context, a count's name),
    # so one comparison gives each change once.
    key: Mapped[str] = mapped_column(String(200))
    # The first reading has nothing before it, so only an ad link has no "before".
    before_snapshot_id: Mapped[UUID | None]
    after_snapshot_id: Mapped[UUID]
    # {"before": 499900, "after": 549900, "currency": "INR", "percent": 10.0}
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    summary: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="new")
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
