"""Quiz Hook: short quizzes that give a result and ask for a way to stay in touch.

A ``quiz`` is a few questions whose answers each lean towards one or more results
(``outcomes``). Its public page (``<pay page>/quiz/<token>``) asks the questions, works out
the result in code (the most points; ties go to the result listed first) and then offers to
send it, asking for an email address or a phone number and, in separate boxes left
unticked, whether the business may send offers by email or WhatsApp. A ``quiz_response`` is
one finished quiz, with the answers given and the result shown; when the person leaves an
address it names the brand's contact made or found for it. A typed address is not proof
that the address is theirs, so a quiz never takes an address off the do-not-contact list.
"""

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
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

STATUSES = ("draft", "live", "closed")
MAX_TITLE = 120
MAX_INTRO = 500
MAX_KEY = 40


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Quiz(IdMixin, TimestampMixin, Base):
    __tablename__ = "quiz"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("asks_email OR asks_phone", name="asks_an_address"),
        CheckConstraint(
            "(status = 'draft') OR published_at IS NOT NULL", name="published_has_time"
        ),
        CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="closed_has_time"),
        Index("ix_quiz_brand", "organization_id", "brand_id", text("created_at DESC")),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(MAX_TITLE))
    intro: Mapped[str | None] = mapped_column(String(MAX_INTRO))
    # [{key, text, answers: [{key, text, points: {outcome key: 1..5}}]}], checked by
    # ``mos.quizzes.service.QuizIn``.
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # [{key, title, text, link_url | null}]
    outcomes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    asks_email: Mapped[bool] = mapped_column(Boolean)
    asks_phone: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(10))
    # Raised by every change once the quiz has been live, so a response names the version
    # (and so the wording and notice) the person saw.
    version: Mapped[int] = mapped_column(Integer)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QuizResponse(IdMixin, Base):
    __tablename__ = "quiz_response"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "quiz_id"],
            ["quiz.organization_id", "quiz.brand_id", "quiz.id"],
            ondelete="CASCADE",
        ),
        # A contact erased (data rights) leaves the response without them.
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            ondelete="SET NULL (contact_id)",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "NOT (email_ok OR whatsapp_ok) OR details_at IS NOT NULL", name="consent_with_details"
        ),
        Index("ix_quiz_response_quiz", "quiz_id", text("created_at DESC"), text("id DESC")),
        Index("ix_quiz_response_contact", "contact_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    quiz_id: Mapped[UUID]
    quiz_version: Mapped[int] = mapped_column(Integer)
    # The answer keys picked, in question order.
    answers: Mapped[list[str]] = mapped_column(JSONB)
    outcome_key: Mapped[str] = mapped_column(String(MAX_KEY))
    contact_id: Mapped[UUID | None]
    # When the person left their details (one time only).
    details_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    whatsapp_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    data_realm: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
