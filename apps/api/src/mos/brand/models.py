from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

GUIDELINE_SECTIONS = (
    "positioning",
    "personality",
    "values",
    "tone_of_voice",
    "logos",
    "color_palettes",
    "typography",
    "photography",
    "graphic_design",
    "approved_terminology",
    "prohibited_terminology",
    "calls_to_action",
    "brand_ambassadors",
    "legal_disclaimers",
    "accessibility",
    "content_examples",
    "competitor_differentiation",
)
KNOWLEDGE_STATUSES = ("confirmed", "ai_proposed", "rejected")
CLAIM_STATUSES = ("draft", "pending_approval", "approved", "rejected", "retired")


class CompanyProfileVersion(IdMixin, Base):
    """Immutable versions; exactly one ``is_current`` per brand (partial unique index)."""

    __tablename__ = "company_profile_version"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "version"),
        Index(
            "uq_company_profile_current",
            "brand_id",
            unique=True,
            postgresql_where="is_current",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_by_type: Mapped[str] = mapped_column(String(20))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GuidelineSectionVersion(IdMixin, Base):
    """One row per version of one guideline section.

    ``confirmed`` rows are company knowledge. ``ai_proposed`` rows are suggestions that a
    person must confirm; they are never used as confirmed knowledge (PRD §3.2).
    """

    __tablename__ = "guideline_section_version"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "section", "version"),
        CheckConstraint(f"section IN {GUIDELINE_SECTIONS}", name="section"),
        CheckConstraint(f"status IN {KNOWLEDGE_STATUSES}", name="status"),
        Index(
            "uq_guideline_current_confirmed",
            "brand_id",
            "section",
            unique=True,
            postgresql_where="is_current AND status = 'confirmed'",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    section: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rationale: Mapped[str | None] = mapped_column(Text)
    source_refs: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    created_by_type: Mapped[str] = mapped_column(String(20))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApprovedClaim(IdMixin, TimestampMixin, Base):
    __tablename__ = "approved_claim"
    __table_args__ = (
        brand_fk(),
        CheckConstraint(f"status IN {CLAIM_STATUSES}", name="status"),
        CheckConstraint(
            "status <> 'approved' OR jsonb_array_length(evidence) > 0 OR no_evidence_acknowledged",
            name="approved_needs_evidence",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    claim_text: Mapped[str] = mapped_column(Text)
    # Words that must appear wherever the claim is used (QA check disclosures_present).
    disclosure: Mapped[str | None] = mapped_column(String(500))
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    no_evidence_acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    markets: Mapped[list[str]] = mapped_column(ARRAY(String(2)), default=list)
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
