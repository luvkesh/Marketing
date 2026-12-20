"""What AI search visibility stores (docs/ENGINEERING_BACKLOG.md "AI search visibility").

- ``ai_search_profile``: one per brand: other spellings of the business's name to count,
  its domains, and the country answers are asked for. Without one, the brand's name, its
  active sites' domains and India are used.
- ``ai_search_question``: a question customers ask an AI assistant in the brand's category
  ("best travel agent in Delhi for Europe trips"). Paused, never deleted.
- ``ai_search_check``: one round of asking every active question to every assistant that
  can be reached; at most one a day per brand and realm. It keeps the names and domains it
  looked for, so an old check still reads the same after the profile changes.
- ``ai_search_answer``: one assistant's answer to one question in one check: whether the
  business was named or cited (found in code, ``mos.ai_search.detect``), the sources, the
  competitors named. An assistant that could not be asked is ``unavailable`` with the
  reason, never counted as "not named".
"""

from datetime import date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

QUESTION_STATUSES: Final = ("active", "paused")
CHECK_STATUSES: Final = ("running", "done")
ANSWER_STATUSES: Final = ("waiting", "answered", "failed", "unavailable")
PROVIDER_KEYS: Final = ("chatgpt", "gemini", "perplexity", "claude", "deepseek")
MAX_ACTIVE_QUESTIONS: Final = 20
MAX_NAMES: Final = 10
MAX_DOMAINS: Final = 10
MAX_ANSWER: Final = 20_000


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AiSearchProfile(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_search_profile"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id"),
        ForeignKeyConstraint(["updated_by"], ["app_user.id"]),
        CheckConstraint("country ~ '^[A-Z][A-Z]$'", name="country_iso"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # Other spellings to count besides the brand's name.
    names: Mapped[list[str]] = mapped_column(ARRAY(String(120)), default=list)
    domains: Mapped[list[str]] = mapped_column(ARRAY(String(253)), default=list)
    country: Mapped[str] = mapped_column(String(2), default="IN")
    updated_by: Mapped[UUID]


class AiSearchQuestion(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_search_question"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "text_key"),
        ForeignKeyConstraint(["created_by"], ["app_user.id"]),
        CheckConstraint(_in("status", QUESTION_STATUSES), name="status_valid"),
        Index("ix_ai_search_question_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    text: Mapped[str] = mapped_column(String(300))
    # The text folded (case, accents, spaces), so the same question is kept once.
    text_key: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_by: Mapped[UUID]


class AiSearchCheck(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_search_check"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "data_realm", "checked_on"),
        ForeignKeyConstraint(["requested_by"], ["app_user.id"]),
        CheckConstraint(_in("status", CHECK_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'done') = (finished_at IS NOT NULL)", name="done_has_time"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_ai_search_check_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    checked_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))
    # What was looked for in the answers, as it was then.
    names: Mapped[list[str]] = mapped_column(JSONB, default=list)
    domains: Mapped[list[str]] = mapped_column(JSONB, default=list)
    country: Mapped[str] = mapped_column(String(2))
    requested_by: Mapped[UUID]
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))


class AiSearchAnswer(IdMixin, TimestampMixin, Base):
    __tablename__ = "ai_search_answer"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("check_id", "question_id", "provider"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "check_id"],
            ["ai_search_check.organization_id", "ai_search_check.brand_id", "ai_search_check.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "question_id"],
            [
                "ai_search_question.organization_id",
                "ai_search_question.brand_id",
                "ai_search_question.id",
            ],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", ANSWER_STATUSES), name="status_valid"),
        CheckConstraint(_in("provider", PROVIDER_KEYS), name="provider_valid"),
        CheckConstraint(
            "(status = 'answered') = (named IS NOT NULL AND cited IS NOT NULL"
            " AND answer IS NOT NULL AND asked_at IS NOT NULL)",
            name="answered_has_facts",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unavailable') OR reason IS NOT NULL", name="says_why"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_ai_search_answer_check", "check_id", "provider"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    check_id: Mapped[UUID]
    question_id: Mapped[UUID]
    # The question as it was asked.
    question: Mapped[str] = mapped_column(String(300))
    provider: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(String(300))
    asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    model: Mapped[str | None] = mapped_column(String(100))
    answer: Mapped[str | None] = mapped_column(Text)
    # NULL until answered: an assistant that was not asked says nothing about the business.
    named: Mapped[bool | None] = mapped_column(Boolean)
    named_as: Mapped[str | None] = mapped_column(String(253))
    cited: Mapped[bool | None] = mapped_column(Boolean)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    competitors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # Gemini's Search Suggestions markup, shown with its answer.
    suggestions_html: Mapped[str | None] = mapped_column(Text)
    data_realm: Mapped[str] = mapped_column(String(10))
