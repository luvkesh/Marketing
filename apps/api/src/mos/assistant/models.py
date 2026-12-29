"""Assistant conversations and their messages.

A conversation belongs to one person (``user_id``) and one brand. Nobody else reads it: every
read in ``mos.assistant.api`` filters by the person, on top of the organization's row-level
security. The assistant's messages never act: they hold text, at most one page to open
(``destination``) and requests the person may confirm (``proposals``), each checked in code
against the catalogues (``destinations``, ``actions``). Whatever the checks dropped is kept,
with the reason, in ``dropped``.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

REALMS = ("live", "demo", "test")
ROLES = ("person", "assistant")
# A person's message is sent. The assistant's reply is pending until the turn ends:
# answered, held (it had a number no tool showed, so no model text is shown) or failed.
STATUSES = ("sent", "pending", "answered", "held", "failed")
ASSISTANT_STATUSES = ("pending", "answered", "held", "failed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AssistantConversation(IdMixin, TimestampMixin, Base):
    __tablename__ = "assistant_conversation"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        Index("ix_assistant_conversation_person", "user_id", "brand_id", "last_message_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # The person it belongs to; nobody else reads it.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    title: Mapped[str] = mapped_column(String(120))
    data_realm: Mapped[str] = mapped_column(String(10))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantMessage(IdMixin, TimestampMixin, Base):
    __tablename__ = "assistant_message"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["assistant_conversation.organization_id", "assistant_conversation.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "reply_to_id"],
            ["assistant_message.organization_id", "assistant_message.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        CheckConstraint(_in("role", ROLES), name="role_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(
            "(role = 'person') = (status = 'sent')", name="person_sends_assistant_replies"
        ),
        CheckConstraint(
            "role <> 'person' OR (text IS NOT NULL AND reply_to_id IS NULL)",
            name="person_has_text",
        ),
        CheckConstraint(
            "role <> 'assistant' OR reply_to_id IS NOT NULL", name="reply_answers_a_message"
        ),
        CheckConstraint(
            "status <> 'answered' OR (text IS NOT NULL AND agent_execution_id IS NOT NULL)",
            name="answered_has_text_and_run",
        ),
        CheckConstraint(
            "status NOT IN ('held', 'failed') OR (reason IS NOT NULL AND text IS NOT NULL)",
            name="held_or_failed_says_why",
        ),
        CheckConstraint(
            "(status IN ('sent', 'pending')) = (finished_at IS NULL)", name="finished_when_done"
        ),
        # One turn at a time per conversation.
        Index(
            "uq_assistant_message_one_pending",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_assistant_message_conversation", "conversation_id", "created_at"),
        Index("ix_assistant_message_person_day", "user_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    conversation_id: Mapped[UUID]
    # The conversation's person, kept on each message for the daily limit.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    role: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10))
    # None while a reply is pending. A held or failed reply has a plain sentence of ours,
    # never the model's text.
    text: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(String(40))
    # The page path the person was on when they wrote (person messages).
    page: Mapped[str | None] = mapped_column(String(200))
    # Person messages: {"items": [{ref, kind, text}], "recent": [page, ...]}, the outline
    # of their page and the last pages they opened in that tab (assistant.turn_request@2).
    screen: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Replies: {ref, kind, text}, the element of the person's screen the reply points at,
    # copied from their message's outline (never the model's words).
    highlight: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The person's message a reply answers.
    reply_to_id: Mapped[UUID | None]
    # {key, record_id, path, prefill?}: a page of the catalogue the person's role may open.
    destination: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Requests from the action catalogue, each with its checked args, the permission it
    # needs, a summary written in code and its status (proposed).
    proposals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # What the checks dropped from the reply: {kind, key, reason}.
    dropped: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # What the reply rests on, as the tools named it ("finding:<id>", "trend:<id>").
    source_refs: Mapped[list[str]] = mapped_column(JSONB, default=list)
    agent_execution_id: Mapped[UUID | None]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
