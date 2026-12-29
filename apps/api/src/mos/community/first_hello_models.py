"""First Hello's records (``mos.community.first_hello``): whether a brand has it on for a
kind of message, and what it did with each comment the community manager sorted for it."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# What First Hello answers: comments on the brand's posts, 4 and 5 star reviews of its
# listing and apps (``mos.reputation.first_hello``), and Instagram and Messenger private
# messages (WhatsApp messages are the sales assistant's).
KINDS = ("comments", "reviews", "messages")
# The platforms with a switch of their own for comments and private messages.
PLATFORMS = ("instagram", "facebook")
MAX_ASSISTANT_NAME = 40
# replied: its reply was asked of the Action Gateway (``reply_id``; the reply's own status
# says whether it was sent, waits for an approval or failed). suggested: the reply waits on
# the comment for a person, because the brand's level keeps the AI's work as advice.
# handed_off: a person answers (``handoff_code`` says why). skipped: nothing to answer (spam,
# no reply needed, or someone got there first).
ANSWER_STATUSES = ("replied", "suggested", "handed_off", "skipped")
HANDOFF_CODES = (
    "escalated",  # an always-human topic: the comment waits for a person
    "complaint",  # an unhappy customer: a person answers, with the suggestion to start from
    "not_confident",  # the community manager was not fully sure
    "needs_check",  # the reply states a number or a link nobody checked
    "always_human",  # the reply promises something (a discount, a date, a refund)
    "not_sent",  # it could not be asked of the gateway (the account, the length)
)
MAX_REASON = 1_000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class FirstHelloSetting(IdMixin, TimestampMixin, Base):
    """Whether First Hello answers one kind of message for the brand. Off until a person
    turns it on; what it may send without a person is the brand's autonomy level for
    ``community.reply`` on each channel, never this row."""

    __tablename__ = "first_hello_setting"
    __table_args__ = (
        brand_fk(),
        # One switch per brand, kind and platform; the brand's switch for all comments has
        # no platform.
        Index(
            "uq_first_hello_setting_switch",
            "brand_id",
            "kind",
            "channel",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(f"channel IS NULL OR {_in('channel', PLATFORMS)}", name="channel_valid"),
        CheckConstraint("kind <> 'messages' OR channel IS NOT NULL", name="messages_per_platform"),
        CheckConstraint("kind <> 'reviews' OR channel IS NULL", name="reviews_whole_brand"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    # instagram or facebook: this platform's switch, which wins over the brand's switch for
    # all comments (no platform). Private messages are always one platform's.
    channel: Mapped[str | None] = mapped_column(String(20))
    enabled: Mapped[bool] = mapped_column(Boolean)
    # The person who last turned it on or off: what it asks for keeps them as the person who
    # started it.
    changed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FirstHelloProfile(IdMixin, TimestampMixin, Base):
    """The name the brand gives its assistant, said when First Hello tells a customer they
    are talking to an automated assistant. Without one it is "the automated assistant"."""

    __tablename__ = "first_hello_profile"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id"),
        CheckConstraint(
            "assistant_name IS NULL OR length(btrim(assistant_name)) > 0", name="name_given"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    assistant_name: Mapped[str | None] = mapped_column(String(MAX_ASSISTANT_NAME))
    changed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FirstHelloAnswer(IdMixin, TimestampMixin, Base):
    """What First Hello did with one comment or one review, kept once for each: exactly one
    of ``comment_id`` and ``review_id`` is set, and its reply is a ``community_reply``
    (``reply_id``) or a ``review_reply`` (``review_reply_id``) to match."""

    __tablename__ = "first_hello_answer"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("comment_id"),
        UniqueConstraint("review_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "review_id"],
            ["review.organization_id", "review.brand_id", "review.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "triage_id"],
            [
                "community_triage.organization_id",
                "community_triage.brand_id",
                "community_triage.id",
            ],
        ),
        CheckConstraint(_in("status", ANSWER_STATUSES), name="status_valid"),
        CheckConstraint(
            f"(status = 'handed_off') = (handoff_code IS NOT NULL) AND (handoff_code IS NULL "
            f"OR {_in('handoff_code', HANDOFF_CODES)})",
            name="handoff_says_why",
        ),
        CheckConstraint("status = 'replied' OR reason IS NOT NULL", name="says_why"),
        CheckConstraint(
            "status <> 'replied' OR reply_id IS NOT NULL OR review_reply_id IS NOT NULL",
            name="replied_has_reply",
        ),
        CheckConstraint("(comment_id IS NULL) <> (review_id IS NULL)", name="one_subject"),
        CheckConstraint("reply_id IS NULL OR comment_id IS NOT NULL", name="reply_on_comment"),
        CheckConstraint(
            "review_reply_id IS NULL OR review_id IS NOT NULL", name="review_reply_on_review"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_first_hello_answer_brand_time", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    comment_id: Mapped[UUID | None]
    review_id: Mapped[UUID | None]
    triage_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(12))
    # The community manager's category and confidence for the comment.
    category: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[str] = mapped_column(String(10))
    # The reply's words, sent or not.
    answer: Mapped[str | None] = mapped_column(String(10_000))
    handoff_code: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(MAX_REASON))
    agent_ref: Mapped[str] = mapped_column(String(80))
    reply_id: Mapped[UUID | None] = mapped_column(ForeignKey("community_reply.id"))
    review_reply_id: Mapped[UUID | None] = mapped_column(ForeignKey("review_reply.id"))
    data_realm: Mapped[str] = mapped_column(String(10))
