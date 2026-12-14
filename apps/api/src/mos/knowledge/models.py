from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

FACT_STATUSES = ("confirmed", "proposed", "rejected", "retracted")
DOCUMENT_STATUSES = (
    "awaiting_upload",  # presigned upload issued, bytes not confirmed yet
    "verifying",  # size, type, checksum and malware checks running
    "stored",  # verified original kept in object storage
    "rejected",  # failed a check (reason in status_reason); object deleted
    "quarantined",  # malware found; object deleted
    "failed",  # a check could not run (e.g. scanner down); retry with /complete
)
SCAN_STATUSES = ("pending", "clean", "infected", "not_scanned")
TRUST_LEVELS = ("internal", "external_untrusted")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class VerifiedBusinessFact(IdMixin, Base):
    """Versioned business facts. Only ``confirmed`` + ``is_current`` rows are company truth.

    Proposals (from agents or people) never count until a person with ``facts.confirm``
    accepts them; the confirmer and time are stored on the row (backlog 1.5.5).
    """

    __tablename__ = "verified_business_fact"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "key", "version"),
        Index("uq_fact_current", "brand_id", "key", unique=True, postgresql_where="is_current"),
        CheckConstraint(_in("status", FACT_STATUSES), name="status_valid"),
        CheckConstraint("NOT is_current OR status = 'confirmed'", name="current_is_confirmed"),
        CheckConstraint(
            "status NOT IN ('confirmed', 'retracted') "
            "OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)",
            name="confirmed_has_confirmer",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    value: Mapped[Any] = mapped_column(JSONB)
    source_ref: Mapped[str | None] = mapped_column(String(500))
    rationale: Mapped[str | None] = mapped_column(Text)
    created_by_type: Mapped[str] = mapped_column(String(20))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[UUID | None]
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeDocument(IdMixin, TimestampMixin, Base):
    """An uploaded source document. Parsing and chunking arrive in the next PR (1.5.2)."""

    __tablename__ = "knowledge_document"
    __table_args__ = (
        brand_fk(),
        Index(
            "uq_knowledge_document_checksum",
            "brand_id",
            "sha256",
            unique=True,
            postgresql_where="sha256 IS NOT NULL AND status NOT IN ('rejected', 'quarantined')",
        ),
        CheckConstraint(_in("status", DOCUMENT_STATUSES), name="status_valid"),
        CheckConstraint(_in("scan_status", SCAN_STATUSES), name="scan_status_valid"),
        CheckConstraint(_in("trust", TRUST_LEVELS), name="trust_valid"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint(
            "status <> 'stored' OR (sha256 IS NOT NULL AND detected_type IS NOT NULL "
            "AND scan_status IN ('clean', 'not_scanned'))",
            name="stored_is_verified",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    declared_type: Mapped[str] = mapped_column(String(100))
    detected_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    trust: Mapped[str] = mapped_column(String(20), default="internal")
    status: Mapped[str] = mapped_column(String(20), default="awaiting_upload")
    status_reason: Mapped[str | None] = mapped_column(String(300))
    scan_status: Mapped[str] = mapped_column(String(20), default="pending")
    scan_engine: Mapped[str | None] = mapped_column(String(50))
    scan_signature: Mapped[str | None] = mapped_column(String(200))
    uploaded_by: Mapped[UUID | None]
