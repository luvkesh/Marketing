"""What reviews and reputation store (growth backlog EG.2; DATABASE_SCHEMA.md).

- ``review``: one review of the brand's business listing or app, read by a connected
  account's sync (resource ``reviews``) and kept once per account and platform id: rating
  (1 to 5), text, the reviewer's public name, when, the brand's reply as the platform shows
  it, flags set in code (``complaint``, ``urgent``, ``needs_reply``), and what the brand did
  (``new``, ``replied``, ``dismissed``).
- ``review_reply``: the brand's reply to one review, sent as ``community.review_reply`` through the
  Action Gateway as the person who asked for it, verified by the platform's read.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import (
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
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

FLAGS: Final = ("complaint", "urgent", "needs_reply")
STATUSES: Final = ("new", "replied", "dismissed")
MAX_TEXT: Final = 10_000
REPLY_STATUSES: Final = ("queued", "awaiting_approval", "sent", "unknown", "failed")
REPLY_FINAL: Final = ("sent", "failed")
MAX_REPLY: Final = 4_000
MAX_REPLY_ATTEMPTS: Final = 5


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Review(IdMixin, TimestampMixin, Base):
    __tablename__ = "review"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("integration_account_id", "platform_review_id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "sync_run_id"], ["sync_run.organization_id", "sync_run.id"]
        ),
        ForeignKeyConstraint(["decided_by"], ["app_user.id"]),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            f"flags <@ ARRAY[{', '.join(repr(f) for f in FLAGS)}]::varchar[]",
            name="flags_valid",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_review_brand", "brand_id", "reviewed_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    # The sync run whose stored platform response first held it (provenance).
    sync_run_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(40))
    platform_review_id: Mapped[str] = mapped_column(String(200))
    rating: Mapped[int] = mapped_column(SmallInteger)
    text: Mapped[str] = mapped_column(String(MAX_TEXT))
    author_name: Mapped[str] = mapped_column(String(200))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    language: Mapped[str | None] = mapped_column(String(16))
    reply_text: Mapped[str | None] = mapped_column(String(MAX_TEXT))
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    flags: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=sql_text("'{}'"), default=list
    )
    status: Mapped[str] = mapped_column(String(10), default="new")
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class ReviewReply(IdMixin, TimestampMixin, Base):
    __tablename__ = "review_reply"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "review_id"],
            ["review.organization_id", "review.brand_id", "review.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("status", REPLY_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status <> 'sent' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name="sent_is_verified",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_REPLY_ATTEMPTS}", name="attempts_range"),
        Index("ix_review_reply_review", "review_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    review_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(MAX_REPLY))
    # Whether the reply was routine when asked for (AUTONOMY_POLICY.md: 4 or 5 stars, no flag
    # but "needs a reply"); a complaint's reply never is.
    routine: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer)
    action_request_id: Mapped[UUID | None]
    external_id: Mapped[str | None] = mapped_column(String(200))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The agent (``id@version``) that wrote it, asked in its own name: First Hello
    # (``mos.reputation.first_hello``); ``requested_by`` is then the person who turned it on.
    requested_by_agent: Mapped[str | None] = mapped_column(String(80))
