"""Brand languages and translations (backlog H.6.1, H.6.2).

- ``brand_language``: one per brand: the languages it publishes in (BCP 47 codes from
  ``LANGUAGES``), its main one, and a glossary of terms kept as written in every language
  (brand and product names).
- ``content_translation``: one language version of an approved channel adaptation: its copy
  by field, checked in code (``mos.languages.service.check``) and approved by a person who
  did not write it. Versions never change their copy; a new copy is a new version. A
  version may be for one of the brand's markets (``market_id``, ``mos.catalog.models.Market``,
  backlog L.3): in one of the market's languages, its prices in the market's currency, kept
  apart from the plain language version and from other markets'. A person writes a version,
  or the translator agent drafts it (``author_execution_id``, backlog L.4).
- ``translation_run``: one ask for the translator to draft a version.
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
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# India first (owner, 2026-12-12): English and the most used regional languages; Odia,
# Assamese and Urdu added with markets (backlog L.2, 2026-12-20).
LANGUAGES = (
    "en-IN",
    "hi-IN",
    "ta-IN",
    "te-IN",
    "bn-IN",
    "mr-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "or-IN",
    "as-IN",
    "ur-IN",
)

STATUSES = ("draft", "approved", "rejected", "superseded")
MAX_TERMS = 200


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class BrandLanguage(IdMixin, TimestampMixin, Base):
    __tablename__ = "brand_language"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id"),
        CheckConstraint(_in("main_language", LANGUAGES), name="main_valid"),
        CheckConstraint(
            f"languages <@ ARRAY[{', '.join(repr(v) for v in LANGUAGES)}]::varchar[]"
            " AND main_language = ANY(languages)",
            name="languages_valid",
        ),
        CheckConstraint(
            f"jsonb_typeof(glossary) = 'array' AND jsonb_array_length(glossary) <= {MAX_TERMS}",
            name="glossary_list",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(10)))
    main_language: Mapped[str] = mapped_column(String(10))
    # [{"term": "Skyways", "note": "brand name"}]: kept exactly as written.
    glossary: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class ContentTranslation(IdMixin, TimestampMixin, Base):
    __tablename__ = "content_translation"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name="fk_content_translation_adaptation",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "market_id"],
            ["market.organization_id", "market.brand_id", "market.id"],
            name="fk_content_translation_market",
        ),
        UniqueConstraint(
            "adaptation_id",
            "language",
            "market_id",
            "version",
            name="uq_content_translation_version",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(_in("language", LANGUAGES), name="language_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint("jsonb_typeof(copy) = 'object'", name="copy_by_field"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)"
            " OR status = 'superseded'",
            name="decided_has_time",
        ),
        CheckConstraint("status <> 'rejected' OR decision_note IS NOT NULL", name="rejected_why"),
        CheckConstraint("decided_by IS NULL OR decided_by <> author_user_id", name="not_author"),
        # A person wrote it, or the translator's run drafted it (backlog L.4): never both.
        CheckConstraint(
            "(author_user_id IS NULL) <> (author_execution_id IS NULL)", name="one_author"
        ),
        ForeignKeyConstraint(
            ["organization_id", "author_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name="fk_content_translation_author_execution",
        ),
        Index(
            "uq_content_translation_approved",
            "adaptation_id",
            "language",
            "market_id",
            unique=True,
            postgresql_where="status = 'approved'",
            postgresql_nulls_not_distinct=True,
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    adaptation_id: Mapped[UUID]
    language: Mapped[str] = mapped_column(String(10))
    market_id: Mapped[UUID | None]
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    copy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The checks it passed or failed: {"passed": bool, "checks": {name: [findings]}}.
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_realm: Mapped[str] = mapped_column(String(10))
    author_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    # The translator's run, when the AI drafted it; any person who may approve decides it.
    author_execution_id: Mapped[UUID | None]
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


TRANSLATION_RUN_STATUSES = ("requested", "working", "done", "failed")
OPEN_TRANSLATION_RUN = ("requested", "working")


class TranslationRun(IdMixin, TimestampMixin, Base):
    """One ask for the AI to draft a language version of an approved adaptation (backlog
    L.4), for a language or one of the brand's markets. The translator's text becomes a
    version in its run's name, checked like any other; a person approves it. One open per
    adaptation, language and market."""

    __tablename__ = "translation_run"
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
            name="fk_translation_run_adaptation",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "market_id"],
            ["market.organization_id", "market.brand_id", "market.id"],
            name="fk_translation_run_market",
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name="fk_translation_run_execution",
        ),
        CheckConstraint(_in("language", LANGUAGES), name="language_valid"),
        CheckConstraint(_in("status", TRANSLATION_RUN_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)", name="finished_has_time"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_says_why"),
        Index(
            "uq_translation_run_open",
            "adaptation_id",
            "language",
            "market_id",
            unique=True,
            postgresql_where="status IN ('requested', 'working')",
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_translation_run_adaptation", "adaptation_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    adaptation_id: Mapped[UUID]
    language: Mapped[str] = mapped_column(String(10))
    market_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(12), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    # The version written from the draft, and what the agent asks its reviewer to check.
    result_translation_id: Mapped[UUID | None]
    notes: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
