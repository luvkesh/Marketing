"""Brand languages and translations (backlog H.6.1, H.6.2).

- ``brand_language``: one per brand: the languages it publishes in (BCP 47 codes from
  ``LANGUAGES``), its main one, and a glossary of terms kept as written in every language
  (brand and product names).
- ``content_translation``: one language version of an approved channel adaptation: its copy
  by field, checked in code (``mos.languages.service.check``) and approved by a person who
  did not write it. Versions never change their copy; a new copy is a new version. A
  version may be for one of the brand's markets (``market_id``, ``mos.catalog.models.Market``,
  backlog L.3): in one of the market's languages, its prices in the market's currency, kept
  apart from the plain language version and from other markets'.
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
    author_user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
