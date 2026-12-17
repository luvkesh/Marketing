"""Content opportunities and their scores (backlog 3.3.1; PRD RES-02).

An opportunity is a topic the brand could create content about, linked to the objectives it
serves, the audience segments it is for and the research findings behind it. Its score
(``mos.opportunities.scoring``) is stored with the breakdown, the methodology and the weight
versions used. Opportunities are rejected, never deleted.
"""

from datetime import datetime
from decimal import Decimal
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
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# new: proposed, not yet looked at. accepted: worth planning. rejected: not pursued (with a
# reason). planned: in a plan (the monthly planning workflow, or a person).
STATUSES = ("new", "accepted", "rejected", "planned")
OPEN_STATUSES = ("new", "accepted")
REALMS = ("live", "demo", "test")
# topic: an idea a person or the analyst put forward. trend: made from a trend signal
# (backlog 6.9.1), which it names. refresh: made from a page that lost search clicks or
# position (backlog 6.10.2), which it names. overlap / gap: made from a query the site's
# pages compete for, or that no page fits (backlog 6.10.3), which it names.
KINDS = ("topic", "trend", "refresh", "overlap", "gap")
CREATORS = ("user", "agent")
SCORE_STATUSES = ("ok", "unavailable")
# A person's request for the opportunity analyst (backlog 3.3.3).
SUGGESTION_STATUSES = ("requested", "analysing", "answered", "failed")
OPEN_SUGGESTION = ("requested", "analysing")
MAX_SUGGESTION_FINDINGS = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _rating(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IS NULL OR {column} BETWEEN 1 AND 5", name=f"{column}_1_5")


class ContentOpportunity(IdMixin, TimestampMixin, Base):
    __tablename__ = "content_opportunity"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint(_in("score_status", SCORE_STATUSES), name="score_status_valid"),
        CheckConstraint("status <> 'rejected' OR status_reason IS NOT NULL", name="rejected_why"),
        CheckConstraint("(score_status = 'ok') = (score IS NOT NULL)", name="score_when_ok"),
        CheckConstraint(
            "(score_status = 'unavailable') = (score_reason IS NOT NULL)", name="reason_when_none"
        ),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("coverage >= 0 AND coverage <= 1", name="coverage_range"),
        _rating("audience_fit"),
        _rating("effort"),
        _rating("risk_level"),
        Index("ix_content_opportunity_brand", "brand_id", "status", "score"),
        ForeignKeyConstraint(
            ["organization_id", "proposed_by_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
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
        Index(
            "uq_content_opportunity_query_page",
            "query_page_signal_id",
            unique=True,
            postgresql_where="query_page_signal_id IS NOT NULL",
        ),
        Index(
            "uq_content_opportunity_refresh",
            "page_refresh_signal_id",
            unique=True,
            postgresql_where="page_refresh_signal_id IS NOT NULL",
        ),
        Index(
            "uq_content_opportunity_trend",
            "trend_signal_id",
            unique=True,
            postgresql_where="trend_signal_id IS NOT NULL",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10), default="topic", server_default="topic")
    trend_signal_id: Mapped[UUID | None]
    page_refresh_signal_id: Mapped[UUID | None]
    query_page_signal_id: Mapped[UUID | None]
    topic: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    risks: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # A person's assessments, 1 to 5 (scoring.FACTORS); NULL: not assessed (unavailable).
    audience_fit: Mapped[int | None] = mapped_column(SmallInteger)
    effort: Mapped[int | None] = mapped_column(SmallInteger)
    risk_level: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(10), default="new")
    status_reason: Mapped[str | None] = mapped_column(String(500))
    # demo (or test) when the organization or any linked finding is; never set by the caller.
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by_id: Mapped[UUID | None]
    # The latest score: kept while the opportunity is open, frozen once rejected or planned.
    score_status: Mapped[str] = mapped_column(String(12))
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    score_reason: Mapped[str | None] = mapped_column(String(40))
    coverage: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    score_breakdown: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    scoring_model_version: Mapped[str] = mapped_column(String(40))
    # 0: the methodology's default factor weights. objective weights: NULL when none were set.
    weights_version: Mapped[int] = mapped_column(Integer)
    objective_weights_version: Mapped[int | None] = mapped_column(Integer)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The opportunity analyst's run that proposed it, when a person accepted its candidate.
    proposed_by_execution_id: Mapped[UUID | None]


def _opportunity_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "brand_id", "opportunity_id"],
        [
            "content_opportunity.organization_id",
            "content_opportunity.brand_id",
            "content_opportunity.id",
        ],
        ondelete="CASCADE",
    )


class OpportunityObjective(IdMixin, Base):
    __tablename__ = "opportunity_objective"
    __table_args__ = (
        _opportunity_fk(),
        ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("opportunity_id", "objective_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    opportunity_id: Mapped[UUID]
    objective_id: Mapped[UUID] = mapped_column(index=True)


class OpportunityAudience(IdMixin, Base):
    __tablename__ = "opportunity_audience"
    __table_args__ = (
        _opportunity_fk(),
        ForeignKeyConstraint(
            ["organization_id", "segment_id"],
            ["audience_segment.organization_id", "audience_segment.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("opportunity_id", "segment_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    opportunity_id: Mapped[UUID]
    segment_id: Mapped[UUID] = mapped_column(index=True)


class OpportunityFinding(IdMixin, Base):
    __tablename__ = "opportunity_finding"
    __table_args__ = (
        _opportunity_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "finding_id"],
            [
                "research_finding.organization_id",
                "research_finding.brand_id",
                "research_finding.id",
            ],
        ),
        UniqueConstraint("opportunity_id", "finding_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    opportunity_id: Mapped[UUID]
    finding_id: Mapped[UUID] = mapped_column(index=True)


class OpportunityWeightSet(IdMixin, Base):
    """The brand's factor weights, in immutable versions (version 0, never stored, is the
    methodology's defaults). Scores record the version they used."""

    __tablename__ = "opportunity_weight_set"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "version"),
        Index(
            "uq_opportunity_weight_set_current",
            "brand_id",
            unique=True,
            postgresql_where="is_current",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    # {factor: raw importance 0-100} and {factor: normalized weight as a decimal string}.
    raw: Mapped[dict[str, int]] = mapped_column(JSONB)
    normalized: Mapped[dict[str, str]] = mapped_column(JSONB)
    created_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OpportunitySuggestion(IdMixin, TimestampMixin, Base):
    """A person's request for the opportunity analyst (backlog 3.3.3). The agent reads the
    brand's active findings and answers with candidate opportunities, kept here: each becomes
    an opportunity only when a person accepts it (``opportunities.suggestions``), and code
    scores it then."""

    __tablename__ = "opportunity_suggestion"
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
        CheckConstraint(_in("status", SUGGESTION_STATUSES), name="status_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL", name="answered_has_run"
        ),
        CheckConstraint("status <> 'failed' OR reason IS NOT NULL", name="failed_has_reason"),
        CheckConstraint(
            f"cardinality(finding_ids) BETWEEN 1 AND {MAX_SUGGESTION_FINDINGS}",
            name="findings_range",
        ),
        Index("ix_opportunity_suggestion_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    focus: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    # The active findings the agent was given, chosen when the person asked.
    finding_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid()))
    workflow_instance_id: Mapped[UUID | None]
    agent_execution_id: Mapped[UUID | None]
    summary: Mapped[str | None] = mapped_column(Text)
    gaps: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confidence: Mapped[str | None] = mapped_column(String(6))
    # The agent's candidates, each with "status" (pending, accepted, rejected), "issues"
    # (why it cannot be accepted), "warnings" and, once a person decided, "opportunity_id",
    # "decided_by", "decided_at" and "note".
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
