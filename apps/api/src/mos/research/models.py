"""Research sources and the findings that cite them (backlog 3.1.1; PRD RES-01).

A finding is a claim about the market, competitors or the audience, with a relevance and an
evidence grade, and it cites one or more sources. Each source records when it was retrieved
and, where it has one, a hash of its content. The database refuses a finding without a
source (a deferred constraint trigger, migration 0037), and links only a finding and a
source of the same brand. Sources and links are never changed; findings are archived, not
deleted.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# reference: a citation a person records (a report, an article, a statistic) with the date
# they read it. knowledge_document: a document in the brand's knowledge base.
# metric_calculation: a stored KPI calculation (measurement), with its inputs. web_page: a
# public page the worker fetched once for a person (ResearchCapture), kept as a snapshot.
# Search Console queries arrive with their task (3.1.6).
SOURCE_KINDS = ("reference", "knowledge_document", "metric_calculation", "web_page")
# A strongest; D weakest. A finding cannot be graded above its best source's cap.
GRADES = ("A", "B", "C", "D")
REALMS = ("live", "demo", "test")
FINDING_STATUSES = ("active", "archived")
CREATORS = ("user", "agent")
# requested: waiting for the worker. captured: the page is a source. refused: it must not or
# cannot be captured (robots.txt, a private address, too large...). failed: it could not be
# reached after retries.
CAPTURE_STATUSES = ("requested", "captured", "refused", "failed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ResearchSource(IdMixin, Base):
    __tablename__ = "research_source"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "knowledge_document_id"],
            ["knowledge_document.organization_id", "knowledge_document.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "metric_calculation_id"],
            ["metric_calculation.organization_id", "metric_calculation.id"],
        ),
        CheckConstraint(_in("kind", SOURCE_KINDS), name="kind_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint(
            "(kind = 'knowledge_document') = (knowledge_document_id IS NOT NULL)",
            name="document_kind_has_document",
        ),
        CheckConstraint(
            "(kind = 'metric_calculation') = (metric_calculation_id IS NOT NULL)",
            name="metric_kind_has_calculation",
        ),
        CheckConstraint(
            "kind <> 'reference' OR url IS NOT NULL OR publisher IS NOT NULL",
            name="reference_says_where",
        ),
        CheckConstraint(
            "kind <> 'web_page' OR (url IS NOT NULL AND content_hash IS NOT NULL "
            "AND snapshot_storage_key IS NOT NULL)",
            name="web_page_has_snapshot",
        ),
        CheckConstraint(_in("max_grade", GRADES), name="max_grade_valid"),
        CheckConstraint("content_hash IS NULL OR content_hash ~ '^[0-9a-f]{64}$'", name="hash_hex"),
        Index("ix_research_source_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(2000))
    publisher: Mapped[str | None] = mapped_column(String(200))
    # When the content was read: the person's date for a reference, the upload for a document.
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    excerpt: Mapped[str | None] = mapped_column(Text)
    knowledge_document_id: Mapped[UUID | None]
    metric_calculation_id: Mapped[UUID | None]
    # A web page: the bytes as fetched, and the text read from them (object storage; the
    # purge deletes both through these *_storage_key columns).
    snapshot_storage_key: Mapped[str | None] = mapped_column(String(500))
    text_storage_key: Mapped[str | None] = mapped_column(String(500))
    # The strongest evidence grade a finding may claim from this source, fixed when it is
    # recorded (research.service.GRADE_CAPS and metric_grade).
    max_grade: Mapped[str] = mapped_column(String(1))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResearchFinding(IdMixin, TimestampMixin, Base):
    __tablename__ = "research_finding"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("evidence_grade", GRADES), name="grade_valid"),
        CheckConstraint(_in("status", FINDING_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("relevance >= 0 AND relevance <= 1", name="relevance_range"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL AND archive_reason IS NOT NULL)",
            name="archived_has_reason",
        ),
        Index("ix_research_finding_brand", "brand_id", "status", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    topic: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text)
    relevance: Mapped[Decimal] = mapped_column(Numeric(3, 2))
    evidence_grade: Mapped[str] = mapped_column(String(1))
    status: Mapped[str] = mapped_column(String(10), default="active")
    # demo (or test) when any cited source is; set from the sources, never by the caller.
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None]
    archive_reason: Mapped[str | None] = mapped_column(String(500))


class ResearchFindingSource(IdMixin, Base):
    """A finding's citation of a source, with where in the source (page, section) and the
    passage it relies on."""

    __tablename__ = "research_finding_source"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "finding_id"],
            [
                "research_finding.organization_id",
                "research_finding.brand_id",
                "research_finding.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            ["research_source.organization_id", "research_source.brand_id", "research_source.id"],
        ),
        UniqueConstraint("finding_id", "source_id"),
        UniqueConstraint("finding_id", "ordinal"),
        CheckConstraint("ordinal >= 1", name="ordinal_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    finding_id: Mapped[UUID]
    source_id: Mapped[UUID] = mapped_column(index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    locator: Mapped[str | None] = mapped_column(String(200))
    quote: Mapped[str | None] = mapped_column(Text)


class ResearchCapture(IdMixin, Base):
    """A person's request to read one public web page into research (backlog 3.1.3). The
    worker fetches it once (research.fetch) and, if it may, stores it as a ``web_page``
    source; a finding then cites that snapshot, so the page is never fetched again for it.
    At most one request per URL and brand waits at a time."""

    __tablename__ = "research_capture"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            ["research_source.organization_id", "research_source.brand_id", "research_source.id"],
        ),
        CheckConstraint(_in("status", CAPTURE_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status = 'captured') = (source_id IS NOT NULL)", name="captured_has_source"
        ),
        CheckConstraint(
            "(status = 'requested') = (finished_at IS NULL)", name="finished_when_done"
        ),
        CheckConstraint(
            "status IN ('requested', 'captured') OR reason IS NOT NULL", name="outcome_has_reason"
        ),
        Index("ix_research_capture_brand", "brand_id", "created_at"),
        Index(
            "uq_research_capture_waiting",
            "organization_id",
            "brand_id",
            "url",
            unique=True,
            postgresql_where=text("status = 'requested'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    url: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(10), default="requested")
    # Why it was refused or failed, as a code (research.fetch), and a detail for people.
    reason: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(500))
    source_id: Mapped[UUID | None]
    requested_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
