"""What the learnings module stores (backlog 8.5.1; DATABASE_SCHEMA.md §2.6).

``learning_record``: one finding of a brand, from one source:

- ``experiment``: an accepted ``experiment_analysis`` (8.1.3) that concluded ``winner`` or
  ``no_difference``;
- ``decision_outcome``: the observed outcome of an evaluated ``ad_decision`` (7.4.3) or
  ``optimization_decision`` (8.2.2, once 8.2.3 fills its outcome in).

Its statement is written in code from the stored numbers (a template, never a model), with
the figures it quotes and references to its evidence. ``causal`` only for a finding from an
accepted analysis labelled ``experimental``; everything else is ``observational``
(correlation only). The database refuses a causal finding from any other source kind.

Status proposed → accepted or rejected (by a person who is not its creator; the database
refuses the same person too) → promoted (a ``confirmed`` business fact written through
``mos.knowledge.facts``, whose id is stored here). Never deleted.
"""

from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

SOURCE_KINDS: Final = ("experiment", "decision_outcome")
CLASSIFICATIONS: Final = ("causal", "observational")
STATUSES: Final = ("proposed", "accepted", "rejected", "promoted")
CREATORS: Final = ("user", "agent", "system")
MAX_EVIDENCE: Final = 50


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class LearningRecord(IdMixin, TimestampMixin, Base):
    __tablename__ = "learning_record"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "experiment_analysis_id"],
            [
                "experiment_analysis.organization_id",
                "experiment_analysis.brand_id",
                "experiment_analysis.id",
            ],
        ),
        CheckConstraint(_in("source_kind", SOURCE_KINDS), name="source_kind_valid"),
        CheckConstraint(_in("classification", CLASSIFICATIONS), name="classification_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("created_by_type", CREATORS), name="creator_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(
            "(source_kind = 'experiment' AND experiment_analysis_id IS NOT NULL AND "
            "num_nonnulls(ad_decision_id, optimization_decision_id) = 0) OR "
            "(source_kind = 'decision_outcome' AND experiment_analysis_id IS NULL AND "
            "num_nonnulls(ad_decision_id, optimization_decision_id) = 1)",
            name="one_source",
        ),
        # Correlation is never called causal: only an experiment's finding may be.
        CheckConstraint(
            "classification <> 'causal' OR source_kind = 'experiment'",
            name="causal_only_from_experiment",
        ),
        CheckConstraint("char_length(btrim(statement)) >= 10", name="statement_stated"),
        CheckConstraint("jsonb_typeof(evidence_refs) = 'array'", name="evidence_list"),
        CheckConstraint(
            f"jsonb_array_length(evidence_refs) BETWEEN 1 AND {MAX_EVIDENCE}",
            name="evidence_given",
        ),
        CheckConstraint("jsonb_typeof(figures) = 'object'", name="figures_object"),
        CheckConstraint(
            "audience IS NULL OR jsonb_typeof(audience) = 'object'", name="audience_object"
        ),
        CheckConstraint(
            "(created_by_type = 'user') = (created_by IS NOT NULL)", name="names_its_creator"
        ),
        CheckConstraint(
            "(status = 'proposed') = (reviewed_by IS NULL) AND "
            "(reviewed_by IS NULL) = (reviewed_at IS NULL)",
            name="reviewed_by_someone",
        ),
        # Creator is never the final reviewer (CLAUDE.md constraint 12).
        CheckConstraint(
            "reviewed_by IS NULL OR created_by IS NULL OR reviewed_by <> created_by",
            name="creator_is_not_reviewer",
        ),
        CheckConstraint(
            "status <> 'rejected' OR review_note IS NOT NULL", name="rejection_says_why"
        ),
        CheckConstraint(
            "(status = 'promoted') = (fact_id IS NOT NULL) AND (fact_id IS NULL) = "
            "(promoted_by IS NULL) AND (promoted_by IS NULL) = (promoted_at IS NULL)",
            name="promoted_names_its_fact",
        ),
        Index(
            "uq_learning_record_analysis",
            "experiment_analysis_id",
            unique=True,
            postgresql_where="experiment_analysis_id IS NOT NULL",
        ),
        Index(
            "uq_learning_record_ad_decision",
            "ad_decision_id",
            unique=True,
            postgresql_where="ad_decision_id IS NOT NULL",
        ),
        Index(
            "uq_learning_record_optimization_decision",
            "optimization_decision_id",
            unique=True,
            postgresql_where="optimization_decision_id IS NOT NULL",
        ),
        Index("ix_learning_record_brand", "brand_id", "status", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source_kind: Mapped[str] = mapped_column(String(20))
    experiment_analysis_id: Mapped[UUID | None]
    ad_decision_id: Mapped[UUID | None] = mapped_column(ForeignKey("ad_decision.id"))
    optimization_decision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("optimization_decision.id")
    )
    # Written in code from the stored numbers (``mos.learnings.service``).
    statement: Mapped[str] = mapped_column(Text)
    # The numbers the statement quotes, as decimal strings copied from the source rows.
    figures: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # ``kind:id`` references (experiment_analysis:, experiment_result:, observation:,
    # ad_decision:, optimization_decision:, kpi:).
    evidence_refs: Mapped[list[str]] = mapped_column(JSONB)
    classification: Mapped[str] = mapped_column(String(20))
    classification_reason: Mapped[str] = mapped_column(Text)
    # Scope: where the finding holds. None: not one channel or format.
    channel: Mapped[str | None] = mapped_column(String(40))
    format: Mapped[str | None] = mapped_column(String(40))
    audience: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    kpi_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    created_by_type: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    promoted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fact_id: Mapped[UUID | None] = mapped_column(ForeignKey("verified_business_fact.id"))
    fact_key: Mapped[str | None] = mapped_column(String(100))
    data_realm: Mapped[str] = mapped_column(String(10))
