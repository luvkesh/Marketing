"""What the experiments module stores (backlog 8.1.2; DATABASE_SCHEMA.md §2.6).

- ``experiment``: a designed test on one brand: its hypothesis and the evidence behind it,
  its kind (``content``: organic posts, an A/B of copy or creative; ``paid`` is refused
  until paid arms exist, 7.4.2 part 2), the registry KPI that judges it (key and version),
  the effect it must be able to detect, alpha and power, the sample each arm needs as
  ``mos.measurement.stats`` computed it, its planned days and its stopping rule (a fixed
  horizon, or O'Brien-Fleming looks with their boundaries). A draft is edited freely; its
  start goes through the Action Gateway (``experiment.start``) and locks the design with
  a hash (``design_hash``). From then on the design columns cannot change: the service
  refuses (409 ``design_locked``) and a trigger refuses it in the database too. Status
  draft → running → stopped (by a person) or concluded (by the analysis, 8.1.3). Never
  deleted.
- ``experiment_arm``: one arm of an experiment, in order, one of them the control. A
  content arm is one of the brand's channel adaptations; its publications are the arm's
  posts. Arms are replaced while the experiment is a draft and part of the locked design.
- ``experiment_analysis`` and ``experiment_result`` (8.1.3): an analysis of a started
  experiment as of a day, with each arm's numbers from ``measurement`` and the conclusion
  code proposes; a reviewer who is not the creator accepts or rejects it.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from sqlalchemy import (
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

KINDS: Final = ("content", "paid")
STATUSES: Final = ("draft", "running", "stopped", "concluded")
TESTS: Final = ("two_proportions", "two_means")
STOPPING_RULES: Final = ("fixed_horizon", "obrien_fleming")
MAX_ARMS: Final = 5
MAX_LOOKS: Final = 10
MAX_EVIDENCE: Final = 20


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Experiment(IdMixin, TimestampMixin, Base):
    __tablename__ = "experiment"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "start_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(_in("test", TESTS), name="test_valid"),
        CheckConstraint(_in("stopping_rule", STOPPING_RULES), name="stopping_rule_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("kpi_version >= 1", name="kpi_version_positive"),
        CheckConstraint("alpha > 0 AND alpha < 0.5", name="alpha_range"),
        CheckConstraint("power >= 0.5 AND power < 1", name="power_range"),
        CheckConstraint("minimum_detectable_effect > 0", name="effect_positive"),
        CheckConstraint("required_sample_per_arm >= 1", name="sample_positive"),
        CheckConstraint("comparisons >= 1", name="comparisons_positive"),
        CheckConstraint(
            "(test = 'two_means') = (baseline_sd IS NOT NULL) AND (baseline_sd IS NULL "
            "OR baseline_sd > 0)",
            name="sd_for_means",
        ),
        CheckConstraint(
            "(stopping_rule = 'obrien_fleming') = (interim_looks IS NOT NULL) AND "
            f"(interim_looks IS NULL OR interim_looks BETWEEN 2 AND {MAX_LOOKS}) AND "
            "(interim_looks IS NULL) = (boundaries IS NULL)",
            name="looks_for_sequential",
        ),
        CheckConstraint("planned_end >= planned_start", name="planned_in_order"),
        CheckConstraint(
            "(status = 'draft') = (design_hash IS NULL) AND (status = 'draft') = "
            "(started_at IS NULL) AND (started_at IS NULL) = (started_by IS NULL)",
            name="started_is_locked",
        ),
        # A stopped experiment may then be concluded (backlog 8.1.3): it keeps its stop.
        CheckConstraint(
            "(status <> 'stopped' OR stopped_at IS NOT NULL) AND (status IN ('stopped', "
            "'concluded') OR stopped_at IS NULL) AND (stopped_at IS NULL) = "
            "(stopped_by IS NULL) AND (stopped_at IS NULL) = (stop_reason IS NULL)",
            name="stopped_says_why",
        ),
        CheckConstraint(
            f"jsonb_typeof(evidence_refs) = 'array' AND jsonb_array_length(evidence_refs) "
            f"BETWEEN 1 AND {MAX_EVIDENCE}",
            name="evidence_listed",
        ),
        Index("ix_experiment_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(200))
    hypothesis: Mapped[str] = mapped_column(Text)
    # References as ``kind:key`` (kpi:, calculation:, observation:, finding:, opportunity:)
    # or https addresses, each checked to exist when the draft is written.
    evidence_refs: Mapped[list[str]] = mapped_column(JSONB)
    kind: Mapped[str] = mapped_column(String(10))
    kpi_key: Mapped[str] = mapped_column(String(64))
    kpi_version: Mapped[int] = mapped_column(SmallInteger)
    # How the KPI is compared: a share of trials (a ``successes / trials * 100`` KPI) or a
    # mean per post. ``sample_unit`` is what one unit of sample is (the trials input, or
    # ``post``).
    test: Mapped[str] = mapped_column(String(20))
    sample_unit: Mapped[str] = mapped_column(String(64))
    # In the KPI's own unit (percent for a share: 5 is 5 %); the effect is absolute.
    baseline: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    baseline_sd: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    minimum_detectable_effect: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    alpha: Mapped[Decimal] = mapped_column(Numeric(6, 5))
    power: Mapped[Decimal] = mapped_column(Numeric(6, 5))
    # Each arm against the control; the sample size uses alpha / comparisons (Bonferroni,
    # an upper bound for the Holm adjustment the analysis applies).
    comparisons: Mapped[int] = mapped_column(SmallInteger)
    required_sample_per_arm: Mapped[int] = mapped_column(Integer)
    exact_sample_per_arm: Mapped[Decimal] = mapped_column(Numeric(20, 4))
    sample_size_method: Mapped[str] = mapped_column(String(60))
    stopping_rule: Mapped[str] = mapped_column(String(20))
    interim_looks: Mapped[int | None] = mapped_column(SmallInteger)
    # The O'Brien-Fleming looks from ``stats.obrien_fleming_spending``: information,
    # cumulative and spent alpha, the z boundary and its nominal p-value; with its method.
    boundaries: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    planned_start: Mapped[date] = mapped_column(Date)
    planned_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    design_hash: Mapped[str | None] = mapped_column(String(64))
    # Each start that needs a new gateway decision (a first one, or after a refusal, a
    # rejected or expired approval or a changed design) is a new attempt and key.
    start_attempts: Mapped[int] = mapped_column(SmallInteger, default=0)
    start_request_id: Mapped[UUID | None]
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    stop_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class ExperimentArm(IdMixin, TimestampMixin, Base):
    __tablename__ = "experiment_arm"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "experiment_id"],
            ["experiment.organization_id", "experiment.brand_id", "experiment.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
        ),
        UniqueConstraint("experiment_id", "position"),
        UniqueConstraint("experiment_id", "name"),
        UniqueConstraint("experiment_id", "adaptation_id"),
        Index(
            "uq_experiment_arm_one_control",
            "experiment_id",
            unique=True,
            postgresql_where=text("is_control"),
        ),
        CheckConstraint(f"position BETWEEN 0 AND {MAX_ARMS - 1}", name="position_range"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    experiment_id: Mapped[UUID] = mapped_column(index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    name: Mapped[str] = mapped_column(String(80))
    is_control: Mapped[bool] = mapped_column(Boolean, default=False)
    # A content arm's channel adaptation (its publications are the arm's posts); paid arms
    # will name campaigns instead.
    adaptation_id: Mapped[UUID | None]


# The analysis (backlog 8.1.3).
CONCLUSIONS: Final = ("winner", "no_difference", "inconclusive", "stopped_early")
ANALYSIS_STATUSES: Final = ("proposed", "accepted", "rejected", "superseded")
CLASSIFICATIONS: Final = ("experimental", "observational")


class ExperimentAnalysis(IdMixin, TimestampMixin, Base):
    """One analysis of a started experiment, as of a day: the conclusion code proposes
    from its arms' results, and a reviewer's verdict. A reviewer is never the experiment's
    creator. A newer analysis supersedes a proposed one; accepting a final conclusion
    concludes the experiment."""

    __tablename__ = "experiment_analysis"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "experiment_id"],
            ["experiment.organization_id", "experiment.brand_id", "experiment.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("conclusion", CONCLUSIONS), name="conclusion_valid"),
        CheckConstraint(_in("status", ANALYSIS_STATUSES), name="status_valid"),
        CheckConstraint(_in("classification", CLASSIFICATIONS), name="classification_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("information >= 0 AND information <= 1", name="information_range"),
        CheckConstraint("(conclusion = 'winner') = (winner_arm_id IS NOT NULL)", name="winner"),
        CheckConstraint(
            "(status IN ('accepted', 'rejected')) = (reviewed_by IS NOT NULL) AND "
            "(reviewed_by IS NULL) = (reviewed_at IS NULL)",
            name="reviewed_by_someone",
        ),
        CheckConstraint(
            "status <> 'rejected' OR review_note IS NOT NULL", name="rejection_says_why"
        ),
        CheckConstraint(
            "status <> 'accepted' OR conclusion <> 'inconclusive'", name="accepts_a_conclusion"
        ),
        Index("ix_experiment_analysis_experiment", "experiment_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    experiment_id: Mapped[UUID]
    design_hash: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(60))
    as_of: Mapped[date] = mapped_column(Date)
    information: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    look: Mapped[int | None] = mapped_column(SmallInteger)
    sample_reached: Mapped[bool] = mapped_column(Boolean)
    conclusion: Mapped[str] = mapped_column(String(20))
    winner_arm_id: Mapped[UUID | None] = mapped_column(ForeignKey("experiment_arm.id"))
    reason: Mapped[str] = mapped_column(Text)
    # experimental: every post counted was published while the experiment ran, within its
    # planned days, on the same channels in every arm; otherwise observational
    # (correlation only).
    classification: Mapped[str] = mapped_column(String(20))
    classification_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    data_realm: Mapped[str] = mapped_column(String(10))


class ExperimentResult(IdMixin, Base):
    """One arm's numbers in one analysis: its sample, its KPI, and against the control the
    effect, its interval, the test statistic, the p-value (raw and Holm-adjusted) and, for
    shares, the chance it beats the control. ``unavailable`` with the reason when the arm
    has no usable numbers (never zero). ``observation_ids`` are the measurement rows used.
    Rows never change."""

    __tablename__ = "experiment_result"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "analysis_id"],
            [
                "experiment_analysis.organization_id",
                "experiment_analysis.brand_id",
                "experiment_analysis.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("analysis_id", "arm_id"),
        CheckConstraint("status IN ('ok', 'unavailable')", name="status_valid"),
        CheckConstraint(
            "(status = 'unavailable') = (reason IS NOT NULL)", name="unavailable_says_why"
        ),
        CheckConstraint("jsonb_typeof(observation_ids) = 'array'", name="observations_listed"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    analysis_id: Mapped[UUID] = mapped_column(index=True)
    arm_id: Mapped[UUID] = mapped_column(ForeignKey("experiment_arm.id"))
    is_control: Mapped[bool] = mapped_column(Boolean)
    posts: Mapped[int] = mapped_column(Integer)
    sample: Mapped[int | None] = mapped_column(Integer)
    successes: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    sd: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(Text)
    sample_reached: Mapped[bool] = mapped_column(Boolean)
    effect: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    ci_low: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    ci_high: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    statistic: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    p_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 10))
    p_adjusted: Mapped[Decimal | None] = mapped_column(Numeric(12, 10))
    probability_beats_control: Mapped[Decimal | None] = mapped_column(Numeric(12, 10))
    method: Mapped[str | None] = mapped_column(String(80))
    observation_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
