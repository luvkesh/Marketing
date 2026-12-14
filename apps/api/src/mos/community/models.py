"""Comments on the brand's posts (backlog 5.6.1), read from the platforms into an inbox."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# new: read, nobody has looked. escalated: a person must answer it (a rule matched, or a
# person said so). handled: answered or acted on elsewhere. dismissed: needs nothing.
STATUSES = ("new", "escalated", "handled", "dismissed")
CATEGORIES = ("question", "praise", "complaint", "spam", "escalate")
# Who put it in its category: a deterministic rule, an agent's suggestion or a person.
CATEGORIZED_BY = ("rule", "agent", "person")
MAX_TEXT = 10_000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CommunityComment(IdMixin, TimestampMixin, Base):
    """One comment on one of the brand's posts, as the platform reported it, with what the
    brand did about it. The platform's ids keep a comment read twice to one row."""

    __tablename__ = "community_comment"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("integration_account_id", "platform_comment_id"),
        # The target of brand-scoped references (the brand's replies to it).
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
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "sync_run_id"], ["sync_run.organization_id", "sync_run.id"]
        ),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            f"category IS NULL OR {_in('category', CATEGORIES)}", name="category_valid"
        ),
        CheckConstraint(
            f"(category IS NULL) = (categorized_by IS NULL) AND (categorized_by IS NULL OR "
            f"{_in('categorized_by', CATEGORIZED_BY)})",
            name="categorized_by_valid",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "status NOT IN ('handled', 'dismissed') OR decided_at IS NOT NULL",
            name="decision_has_time",
        ),
        Index("ix_community_comment_brand_time", "brand_id", "commented_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    # The platform's id for the post it is on, and our publication of that post if any.
    post_ref: Mapped[str] = mapped_column(String(200))
    publication_id: Mapped[UUID | None]
    platform_comment_id: Mapped[str] = mapped_column(String(200))
    parent_ref: Mapped[str | None] = mapped_column(String(200))
    author_ref: Mapped[str] = mapped_column(String(200))
    author_name: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(String(MAX_TEXT))
    commented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The stored platform response it came from (measurement's sync run).
    sync_run_id: Mapped[UUID]
    data_realm: Mapped[str] = mapped_column(String(10))
    category: Mapped[str | None] = mapped_column(String(20))
    categorized_by: Mapped[str | None] = mapped_column(String(10))
    # The rule and the words that escalated it (``escalation_terms@1: refund``).
    escalated_because: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(1000))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# queued: waiting for the reply workflow. awaiting_approval: the gateway asked for an
# approval. sent: the platform's own read returned the reply. unknown: the platform never
# said and reading did not settle it. failed: refused (by the gateway or the platform).
REPLY_STATUSES = ("queued", "awaiting_approval", "sending", "sent", "unknown", "failed")
REPLY_FINAL = ("sent", "failed")
MAX_REPLY = 10_000
MAX_REPLY_ATTEMPTS = 5


class CommunityReply(IdMixin, TimestampMixin, Base):
    """The brand's reply to one comment, sent as ``community.reply`` through the Action
    Gateway as the person who asked for it. Its id is the idempotency key of every attempt,
    so one request makes at most one reply."""

    __tablename__ = "community_reply"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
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
        Index("ix_community_reply_comment", "comment_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    comment_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(MAX_REPLY))
    # The comment was escalated when the reply was asked for: a person wrote it.
    on_escalated: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer)
    action_request_id: Mapped[UUID | None]
    external_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(1000))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
