"""The WhatsApp sales assistant's records: whether a brand has it on, and what it did with
each customer message it was given (``mos.community.sales_assistant``)."""

from datetime import datetime
from typing import Any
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# requested: the message waits for the assistant. answering: it is reading it.
# replied: its answer passed the checks and was asked of the Action Gateway as a reply
# (``reply_id``; the reply's own status says whether it was sent, waits for an approval or
# failed). drafted: its answer passed the checks, but the brand's autonomy level keeps the
# assistant's work as advice, so the draft waits for a person. handed_off: a person answers
# (``handoff_code`` says why). skipped: nothing left to answer (a person got there first).
# failed: the assistant could not run; the message waits in the inbox as any other.
ANSWER_STATUSES = (
    "requested",
    "answering",
    "replied",
    "drafted",
    "handed_off",
    "skipped",
    "failed",
)
OPEN_ANSWERS = ("requested", "answering")
# Why a person answers instead (decided in code, never by the model alone).
HANDOFF_CODES = (
    "assistant_asked",  # the assistant itself asked for a person
    "intent",  # an order, a booking, a complaint or something else a person handles
    "not_confident",  # the assistant was not sure
    "always_human",  # the answer names an always-human topic (escalation_terms@1)
    "no_product",  # an answer about products that cites none
    "invalid_answer",  # the answer failed the checks (an invented figure, a link, too long)
)
MAX_ANSWER = 10_000
MAX_REASON = 1_000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SalesAssistantSetting(IdMixin, TimestampMixin, Base):
    """Whether the brand's WhatsApp sales assistant is on. Off until a person turns it on;
    what it may send without a person is the brand's autonomy level for ``whatsapp.reply``,
    never this row."""

    __tablename__ = "sales_assistant_setting"
    __table_args__ = (brand_fk(), UniqueConstraint("brand_id"))

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    enabled: Mapped[bool] = mapped_column(Boolean)
    # The person who last turned it on or off: replies it asks for keep them as the person
    # who started it.
    changed_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SalesAssistantAnswer(IdMixin, TimestampMixin, Base):
    """What the assistant did with one customer message, kept once per message."""

    __tablename__ = "sales_assistant_answer"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("comment_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
        ),
        CheckConstraint(_in("status", ANSWER_STATUSES), name="status_valid"),
        CheckConstraint(
            f"(status = 'handed_off') = (handoff_code IS NOT NULL) AND (handoff_code IS NULL "
            f"OR {_in('handoff_code', HANDOFF_CODES)})",
            name="handoff_says_why",
        ),
        CheckConstraint(
            "status NOT IN ('handed_off', 'skipped', 'failed') OR reason IS NOT NULL",
            name="says_why",
        ),
        CheckConstraint("status <> 'replied' OR reply_id IS NOT NULL", name="replied_has_reply"),
        CheckConstraint(
            "status NOT IN ('replied', 'drafted') OR answer IS NOT NULL", name="answer_kept"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_sales_assistant_answer_brand_time", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    comment_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(12))
    # The person who had the assistant on when the message arrived.
    started_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The assistant's words, kept for the person who picks the chat up even when not sent.
    answer: Mapped[str | None] = mapped_column(String(MAX_ANSWER))
    intent: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[str | None] = mapped_column(String(10))
    # The catalog products the answer rests on (their SKUs as given to the assistant).
    product_refs: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list)
    handoff_code: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(MAX_REASON))
    # The checks' findings on the answer (codes only).
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    agent_ref: Mapped[str | None] = mapped_column(String(80))
    agent_execution_id: Mapped[UUID | None]
    workflow_instance_id: Mapped[UUID | None]
    reply_id: Mapped[UUID | None] = mapped_column(ForeignKey("community_reply.id"))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
