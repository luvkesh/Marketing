"""Research sources and the findings that cite them (backlog 3.1.1; PRD RES-01).

A finding is a claim about the market, competitors or the audience, with a relevance and an
evidence grade, and it cites one or more sources. Each source records when it was retrieved
and, where it has one, a hash of its content. The database refuses a finding without a
source (a deferred constraint trigger, migration 0037), and links only a finding and a
source of the same brand. Sources and links are never changed; findings are archived, not
deleted.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# reference: a citation a person records (a report, an article, a statistic) with the date
# they read it. knowledge_document: a document in the brand's knowledge base.
# metric_calculation: a stored KPI calculation (measurement), with its inputs. web_page: a
# public page the worker fetched once for a person (ResearchCapture), kept as a snapshot.
# search_query_report: Search Console queries over a period, as measurement computed them.
# trend_signal: a trend computed in code from stored numbers (``mos.research.trends``).
# page_refresh_signal: a page that lost search clicks or position (``mos.research.refreshes``).
# query_page_signal: a query the site's pages compete for, or no page fits
# (``mos.research.query_pages``).
SOURCE_KINDS = (
    "reference",
    "knowledge_document",
    "metric_calculation",
    "web_page",
    "search_query_report",
    "trend_signal",
    "page_refresh_signal",
    "query_page_signal",
)
# A strongest; D weakest. A finding cannot be graded above its best source's cap.
GRADES = ("A", "B", "C", "D")
REALMS = ("live", "demo", "test")
FINDING_STATUSES = ("active", "archived")
CREATORS = ("user", "agent")
# requested: waiting for the worker. captured: the page is a source. refused: it must not or
# cannot be captured (robots.txt, a private address, too large...). failed: it could not be
# reached after retries.
CAPTURE_STATUSES = ("requested", "captured", "refused", "failed")
# Reading the brand's own site (backlog 3.2.1): requested (waiting for the worker), reading
# (its pages are captures, read one at a time), read (every page has an outcome), failed
# (the site could not be read: unknown host, robots.txt unreachable...).
SITE_READ_STATUSES = ("requested", "reading", "read", "failed")
OPEN_SITE_READ = ("requested", "reading")
# Guideline proposals from a site read (backlog 3.2.1): requested (waiting for the workflow),
# drafting (the brand profiler is reading), proposed (its proposals wait on the Guidelines
# page), failed (with the reason; ask again).
PROFILE_DRAFT_STATUSES = ("requested", "drafting", "proposed", "failed")
OPEN_PROFILE_DRAFT = ("requested", "drafting")
TREND_SCOUT_STATUSES = ("requested", "scouting", "found", "failed")
OPEN_TREND_SCOUT = ("requested", "scouting")
# A question for the research agent: requested (waiting for the workflow), researching,
# answered (its findings are proposals people accept or reject one by one), failed (with
# the reason; ask again).
QUESTION_STATUSES = ("requested", "researching", "answered", "failed")
# Who answers a question: the market researcher reads the listed sources; the keyword
# analyst groups the queries of one Search Console query report (backlog 3.1.6).
QUESTION_AGENTS = ("d2.market_researcher", "d2.keyword_analyst")
OPEN_QUESTION = ("requested", "researching")
PROPOSAL_STATUSES = ("pending", "accepted", "rejected")
# Trend signals (backlog 6.9.1). Where a trend comes from; what it measures; rising (the
# number grew from a complete previous window) or emerging (not listed before, so how much
# it grew is unavailable). new: not looked at; dismissed: not pursued (with a reason); used:
# an opportunity was made from it.
TREND_SOURCES = ("search_console",)
TREND_MEASURES = ("impressions",)
TREND_KINDS = ("rising", "emerging")
TREND_STATUSES = ("new", "dismissed", "used")
# Pages that lost search clicks or position (backlog 6.10.2): same statuses as trends.
REFRESH_SOURCES = ("search_console",)
REFRESH_STATUSES = TREND_STATUSES
# Queries and the site's pages (backlog 6.10.3): overlap (two or more pages compete) or gap
# (impressions but no page that fits); same statuses as trends.
QUERY_PAGE_KINDS = ("overlap", "gap")
QUERY_PAGE_STATUSES = TREND_STATUSES
# What a scan of the brand's own site found (backlog 1.4.7): scanned (``found`` holds it),
# failed (no page of the read could be read; with the reason).
BRAND_SCAN_STATUSES = ("scanned", "failed")
SCAN_PICTURE_STATUSES = ("stored", "refused")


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
        ForeignKeyConstraint(
            ["organization_id", "search_query_report_id"],
            ["search_query_report.organization_id", "search_query_report.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "trend_signal_id"],
            ["trend_signal.organization_id", "trend_signal.brand_id", "trend_signal.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "page_refresh_signal_id"],
            [
                "page_refresh_signal.organization_id",
                "page_refresh_signal.brand_id",
                "page_refresh_signal.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "query_page_signal_id"],
            [
                "query_page_signal.organization_id",
                "query_page_signal.brand_id",
                "query_page_signal.id",
            ],
        ),
        CheckConstraint(_in("kind", SOURCE_KINDS), name="kind_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint(
            "(kind = 'query_page_signal') = (query_page_signal_id IS NOT NULL)",
            name="query_page_kind_has_signal",
        ),
        CheckConstraint(
            "(kind = 'knowledge_document') = (knowledge_document_id IS NOT NULL)",
            name="document_kind_has_document",
        ),
        CheckConstraint(
            "(kind = 'metric_calculation') = (metric_calculation_id IS NOT NULL)",
            name="metric_kind_has_calculation",
        ),
        CheckConstraint(
            "(kind = 'search_query_report') = (search_query_report_id IS NOT NULL)",
            name="query_kind_has_report",
        ),
        CheckConstraint(
            "(kind = 'trend_signal') = (trend_signal_id IS NOT NULL)",
            name="trend_kind_has_signal",
        ),
        CheckConstraint(
            "(kind = 'page_refresh_signal') = (page_refresh_signal_id IS NOT NULL)",
            name="refresh_kind_has_signal",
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
    search_query_report_id: Mapped[UUID | None]
    trend_signal_id: Mapped[UUID | None]
    page_refresh_signal_id: Mapped[UUID | None]
    query_page_signal_id: Mapped[UUID | None]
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
        ForeignKeyConstraint(
            ["organization_id", "proposed_by_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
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
    # The research agent's run that proposed it, when a person accepted an agent's proposal
    # (created_by_* then name that person).
    proposed_by_execution_id: Mapped[UUID | None]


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


class ResearchSiteRead(IdMixin, Base):
    """An owner's request to read the brand's own website into research (backlog 3.2.1).
    The owner confirms the domain; the worker reads robots.txt and the sitemaps, picks at
    most ``max_pages`` pages of the site that robots.txt allows, and captures each one
    (``ResearchCapture`` rows naming this read). At most one read per brand runs at a time."""

    __tablename__ = "research_site_read"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("status", SITE_READ_STATUSES), name="status_valid"),
        CheckConstraint("max_pages BETWEEN 1 AND 50", name="max_pages_valid"),
        CheckConstraint(
            "(status IN ('requested', 'reading')) = (finished_at IS NULL)",
            name="finished_when_done",
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failure_has_reason"),
        Index("ix_research_site_read_brand", "brand_id", "created_at"),
        Index(
            "uq_research_site_read_open",
            "organization_id",
            "brand_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'reading')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # The site's host name as the owner confirmed it (lower case, IDNA), without "www.".
    domain: Mapped[str] = mapped_column(String(253))
    max_pages: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="requested")
    reason: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(500))
    # The sitemaps that were read, and how many of the site's pages they listed.
    sitemaps: Mapped[list[str]] = mapped_column(ARRAY(String(2000)), default=list)
    pages_listed: Mapped[int | None] = mapped_column(Integer)
    # The site's pages the sitemaps listed, one address per line, in object storage
    # (backlog 6.3.3: a technical audit checks the site's links against them).
    listed_storage_key: Mapped[str | None] = mapped_column(String(500))
    requested_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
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
            "ix_research_capture_site_read",
            "site_read_id",
            postgresql_where=text("site_read_id IS NOT NULL"),
        ),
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
    # Set when the page is one of a site read's (backlog 3.2.1).
    site_read_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchQuestion(IdMixin, TimestampMixin, Base):
    """A person's question for the research agent (backlog 3.1.5) or the keyword analyst
    (3.1.6). The agent answers with findings, kept here as proposals: each becomes a finding
    only when a person accepts it (``research.questions``)."""

    __tablename__ = "research_question"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", QUESTION_STATUSES), name="status_valid"),
        CheckConstraint(_in("agent_key", QUESTION_AGENTS), name="agent_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL", name="answered_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        CheckConstraint("cardinality(source_ids) BETWEEN 1 AND 30", name="sources_range"),
        Index("ix_research_question_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    question: Mapped[str] = mapped_column(String(500))
    agent_key: Mapped[str] = mapped_column(
        String(64), default="d2.market_researcher", server_default="d2.market_researcher"
    )
    status: Mapped[str] = mapped_column(String(12), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The sources the agent was given (at most 30), chosen when the question was asked.
    source_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid()))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    summary: Mapped[str | None] = mapped_column(Text)
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confidence: Mapped[str | None] = mapped_column(String(6))
    # The agent's findings, each with "status" (pending, accepted, rejected) and, once a
    # person decided, "finding_id", "decided_by", "decided_at" and "note".
    proposals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchProfileDraft(IdMixin, TimestampMixin, Base):
    """A person's request for guideline proposals from a read of the brand's own site
    (backlog 3.2.1). The brand profiler reads the site's pages and proposes guideline
    sections; each becomes an AI-proposed section (``brand.service.propose_section``) that a
    person confirms or rejects on the Guidelines page. Nothing is confirmed here."""

    __tablename__ = "research_profile_draft"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", PROFILE_DRAFT_STATUSES), name="status_valid"),
        CheckConstraint(
            "status <> 'proposed' OR agent_execution_id IS NOT NULL", name="proposed_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        Index("ix_research_profile_draft_brand", "brand_id", "created_at"),
        Index(
            "uq_research_profile_draft_open",
            "organization_id",
            "brand_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'drafting')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_read_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    summary: Mapped[str | None] = mapped_column(Text)
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confidence: Mapped[str | None] = mapped_column(String(6))
    # The agent's proposals as kept: section, text, rationale, citations (source_id, quote,
    # title, url), warnings, and guideline_id, the AI-proposed guideline section version.
    proposals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchBusinessDraft(IdMixin, TimestampMixin, Base):
    """The business profiler's setup answers for a new business, from the read of its own
    site that setup started (``mos.research.business_drafts``). Setup shows them filled in for
    the person to edit and save; nothing here is saved to the business profile."""

    __tablename__ = "research_business_draft"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("site_read_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", PROFILE_DRAFT_STATUSES), name="status_valid"),
        CheckConstraint(
            "status <> 'proposed' OR agent_execution_id IS NOT NULL", name="proposed_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        Index("ix_research_business_draft_brand", "brand_id", "created_at"),
        Index(
            "uq_research_business_draft_open",
            "organization_id",
            "brand_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'drafting')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_read_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    # The person whose read of the site started it.
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    # The agent's answer as kept (business_profile.proposal@1), each citation with the page's
    # title and url, and "warnings": what its checks flagged, in plain words.
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(String(1000))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrendScout(IdMixin, TimestampMixin, Base):
    """One run of the trend scout (``mos.research.trend_scouts``): the big events and viral
    trends ahead that the agent named from its own knowledge, with no source read. Each item
    keeps its own id so the Studio can keep it as an inspiration; all are suggestions for a
    person to check (classification ``estimated``)."""

    __tablename__ = "trend_scout"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
        ),
        CheckConstraint(_in("status", TREND_SCOUT_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "status <> 'found' OR agent_execution_id IS NOT NULL", name="found_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        Index("ix_trend_scout_brand", "brand_id", "created_at"),
        Index(
            "uq_trend_scout_open",
            "organization_id",
            "brand_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'scouting')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    horizon_days: Mapped[int]
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    summary: Mapped[str | None] = mapped_column(String(1000))
    knowledge_note: Mapped[str | None] = mapped_column(String(500))
    # trend_scout.findings@1 items as kept, each with "id" (a uuid as text).
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrendSignal(IdMixin, Base):
    """A trend in the brand's own numbers, computed in code (``mos.research.trends``,
    methodology in ``mos.measurement.search_trends``): what was counted, over which two
    windows, and how much it grew. A missing number is NULL with the reason, never 0.
    Signals are never changed except their status; one per source, term and window."""

    __tablename__ = "trend_signal"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "data_source_id", "term", "current_end"),
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
        ),
        CheckConstraint(_in("source", TREND_SOURCES), name="source_valid"),
        CheckConstraint(_in("measure", TREND_MEASURES), name="measure_valid"),
        CheckConstraint(_in("kind", TREND_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", TREND_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "current_end - current_start = previous_end - previous_start "
            "AND previous_end < current_start AND current_start <= current_end",
            name="windows_valid",
        ),
        CheckConstraint("current_value >= 0 AND current_days >= 1", name="current_counted"),
        CheckConstraint("previous_days >= 0", name="previous_days_valid"),
        CheckConstraint("(growth IS NULL) = (growth_reason IS NOT NULL)", name="growth_or_why"),
        CheckConstraint(
            "kind <> 'rising' OR (growth IS NOT NULL AND previous_value > 0)",
            name="rising_has_growth",
        ),
        CheckConstraint(
            "kind <> 'emerging' OR (previous_value IS NULL AND previous_days = 0)",
            name="emerging_not_listed",
        ),
        CheckConstraint("status <> 'dismissed' OR status_reason IS NOT NULL", name="dismissed_why"),
        Index("ix_trend_signal_brand", "brand_id", "status", "current_end"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(20))
    data_source_id: Mapped[UUID]
    # The search query (or, later, the article or topic), as the source listed it.
    term: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))
    measure: Mapped[str] = mapped_column(String(20))
    current_start: Mapped[date] = mapped_column(Date)
    current_end: Mapped[date] = mapped_column(Date)
    previous_start: Mapped[date] = mapped_column(Date)
    previous_end: Mapped[date] = mapped_column(Date)
    current_value: Mapped[int] = mapped_column(BigInteger)
    # Days of the window on which the source listed the term.
    current_days: Mapped[int] = mapped_column(SmallInteger)
    # NULL: the term was not listed in the previous window, which is not zero.
    previous_value: Mapped[int | None] = mapped_column(BigInteger)
    previous_days: Mapped[int] = mapped_column(SmallInteger)
    # (current - previous) / previous, 4 places; NULL with the reason when it cannot be known.
    growth: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    growth_reason: Mapped[str | None] = mapped_column(String(40))
    # The source's other numbers for the windows (clicks), keyed "current" and "previous".
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # The source may still revise these numbers (within its settlement days).
    provisional: Mapped[bool] = mapped_column(Boolean)
    methodology: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="new")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    status_changed_by: Mapped[UUID | None]
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PageRefreshSignal(IdMixin, Base):
    """A page that lost search clicks or position over 28 days, computed in code
    (``mos.research.refreshes``, methodology in ``mos.measurement.page_declines``): the
    page's numbers for both windows, each as the ``MetricValue`` measurement gave, and the
    changes. A change that cannot be computed is NULL with the reason, never 0. Never
    changed except its status; one per source, page and window."""

    __tablename__ = "page_refresh_signal"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "data_source_id", "url", "current_end"),
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
        ),
        CheckConstraint(_in("source", REFRESH_SOURCES), name="source_valid"),
        CheckConstraint(_in("status", REFRESH_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "current_end - current_start = previous_end - previous_start "
            "AND previous_end < current_start AND current_start <= current_end",
            name="windows_valid",
        ),
        CheckConstraint("clicks_lost OR position_lost", name="lost_something"),
        CheckConstraint("clicks_before >= 0 AND clicks_after >= 0", name="clicks_counted"),
        CheckConstraint(
            "(click_change IS NULL) = (click_change_reason IS NOT NULL)", name="click_change_or_why"
        ),
        CheckConstraint(
            "(position_change IS NULL) = (position_change_reason IS NOT NULL)",
            name="position_change_or_why",
        ),
        CheckConstraint("NOT clicks_lost OR click_change < 0", name="clicks_lost_fell"),
        CheckConstraint("NOT position_lost OR position_change > 0", name="position_lost_worse"),
        CheckConstraint("status <> 'dismissed' OR status_reason IS NOT NULL", name="dismissed_why"),
        Index("ix_page_refresh_signal_brand", "brand_id", "status", "current_end"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(20))
    data_source_id: Mapped[UUID]
    # The page as the source reads it.
    url: Mapped[str] = mapped_column(String(200))
    clicks_lost: Mapped[bool] = mapped_column(Boolean)
    position_lost: Mapped[bool] = mapped_column(Boolean)
    current_start: Mapped[date] = mapped_column(Date)
    current_end: Mapped[date] = mapped_column(Date)
    previous_start: Mapped[date] = mapped_column(Date)
    previous_end: Mapped[date] = mapped_column(Date)
    clicks_before: Mapped[int] = mapped_column(BigInteger)
    clicks_after: Mapped[int] = mapped_column(BigInteger)
    # NULL: unavailable (the reason is on the stored value), never 0.
    impressions_before: Mapped[int | None] = mapped_column(BigInteger)
    impressions_after: Mapped[int | None] = mapped_column(BigInteger)
    position_before: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    position_after: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    # (after - before) / before, 4 places; NULL with the reason.
    click_change: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    click_change_reason: Mapped[str | None] = mapped_column(String(40))
    # after - before in places (positive is worse); NULL with the reason.
    position_change: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    position_change_reason: Mapped[str | None] = mapped_column(String(40))
    # {"before": [MetricValue...], "after": [MetricValue...]}, as measurement gave them.
    values: Mapped[dict[str, Any]] = mapped_column(JSONB)
    provisional: Mapped[bool] = mapped_column(Boolean)
    methodology: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="new")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    status_changed_by: Mapped[UUID | None]
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class QueryPageSignal(IdMixin, Base):
    """A query two or more of the site's pages compete for (``overlap``), or that has
    impressions but no page that fits it (``gap``), computed in code (``mos.research.
    query_pages``, methodology in ``mos.measurement.query_overlaps``) from the listed
    Search Console rows per query and page: the query's totals and each listed page's
    numbers as ``MetricValue``s. Never changed except its status; one per source, query and
    window."""

    __tablename__ = "query_page_signal"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("brand_id", "data_source_id", "query", "window_end"),
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
        ),
        CheckConstraint(_in("source", REFRESH_SOURCES), name="source_valid"),
        CheckConstraint(_in("kind", QUERY_PAGE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", QUERY_PAGE_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("window_start <= window_end", name="window_valid"),
        CheckConstraint("impressions >= 0 AND clicks >= 0", name="counted"),
        CheckConstraint("jsonb_array_length(pages) >= 1", name="names_pages"),
        CheckConstraint(
            "kind <> 'overlap' OR jsonb_array_length(pages) >= 2", name="overlap_two_pages"
        ),
        CheckConstraint("status <> 'dismissed' OR status_reason IS NOT NULL", name="dismissed_why"),
        Index("ix_query_page_signal_brand", "brand_id", "status", "window_end"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(20))
    data_source_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    # The search query as the source listed it.
    query: Mapped[str] = mapped_column(String(200))
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    # Of the listed rows only: at least these numbers.
    impressions: Mapped[int] = mapped_column(BigInteger)
    clicks: Mapped[int] = mapped_column(BigInteger)
    # The best average position of a listed page; NULL when none is known.
    best_position: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    # The query's clicks, impressions and position as MetricValues.
    totals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Each listed page: url, days listed, share of the query's impressions, competes, and
    # its values (MetricValues); most impressions first.
    pages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    provisional: Mapped[bool] = mapped_column(Boolean)
    methodology: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="new")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    status_changed_by: Mapped[UUID | None]
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BrandScan(IdMixin, Base):
    """What code read from one finished read of the brand's own website (backlog 1.4.7):
    its name, tagline, colours, fonts, logos, images, products and social profiles, with
    the pages each came from (``found``), and what changed since the brand's previous scan
    (``changes``; NULL for the first). It is a proposal: nothing here is brand knowledge
    until a person picks what to keep. Only ``applied``, ``applied_by`` and ``applied_at``
    change afterwards (a trigger keeps the rest)."""

    __tablename__ = "brand_scan"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("site_read_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
        ),
        CheckConstraint(_in("status", BRAND_SCAN_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failure_has_reason"),
        CheckConstraint("pages_scanned >= 0", name="pages_counted"),
        Index("ix_brand_scan_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_read_id: Mapped[UUID]
    domain: Mapped[str] = mapped_column(String(253))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(40))
    pages_scanned: Mapped[int] = mapped_column(Integer)
    found: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The scan this one is compared with; NULL (and ``changes`` NULL) for the brand's first.
    previous_scan_id: Mapped[UUID | None]
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # What a person kept from it, by kind (backlog 1.4.7 part 2).
    applied: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    applied_by: Mapped[UUID | None]
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BrandScanPicture(IdMixin, Base):
    """Our own copy of one logo or photo a scan found on the brand's website
    (``mos.research.scan_pictures``), so setup can show it whatever the site allows other
    pages to show; or why it could not be copied. Not brand knowledge: a person still picks
    what to keep, and kept pictures are copied into the media library as before."""

    __tablename__ = "brand_scan_picture"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "brand_scan_id"],
            ["brand_scan.organization_id", "brand_scan.brand_id", "brand_scan.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("brand_scan_id", "url"),
        CheckConstraint(_in("status", SCAN_PICTURE_STATUSES), name="status_valid"),
        CheckConstraint(
            "status <> 'stored' OR (storage_key IS NOT NULL AND media_type IS NOT NULL)",
            name="stored_has_object",
        ),
        CheckConstraint("status <> 'refused' OR reason IS NOT NULL", name="refused_has_reason"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    brand_scan_id: Mapped[UUID]
    # The address on the site, as the scan found it.
    url: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(40))
    storage_key: Mapped[str | None] = mapped_column(String(500))
    media_type: Mapped[str | None] = mapped_column(String(20))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
