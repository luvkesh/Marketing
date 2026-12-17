"""What the optimization module stores (backlog 8.2.1; DATABASE_SCHEMA.md §2.6).

- ``optimization_threshold``: the organization's own sufficiency thresholds (AUTONOMY_POLICY.md
  §5), one row per organization. An organization without one uses the platform minimums.
  They may be raised, never set below the platform minimums nor above its maximums (checked
  in code and by the database). Changed only by a person with ``governance.manage``,
  audited.
- ``optimization_decision`` (backlog 8.2.2): one evaluation of a paid campaign by
  ``mos.optimization.scoring``. The sufficiency gate first: when it fails, the decision is
  ``insufficient_data`` and proposes nothing. Otherwise the candidates (keep, scale down,
  scale up, pause; a swap only when the campaign has ad sets) with their scores against the
  brand's objective weight set, those excluded by a floor with the reason, the choice after
  hysteresis, its rationale, the observations it rests on, the weight set's version, the
  gate's result, the method versions and the inputs it was scored over (so replaying it
  gives the same scores and choice, P8 exit criterion 4). It only proposes: the action
  request (8.4.1) and the observed outcome (8.2.3) come later. Never deleted.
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
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# The platform's bounds: (minimum, maximum) per threshold. The minimums are §5's defaults.
BOUNDS: Final[dict[str, tuple[int, int]]] = {
    "min_impressions": (1_000, 10_000_000),
    "min_conversions": (30, 100_000),
    "min_clicks": (30, 1_000_000),
    "cooling_off_hours": (72, 720),
}


class OptimizationThreshold(IdMixin, TimestampMixin, Base):
    __tablename__ = "optimization_threshold"
    __table_args__ = (
        UniqueConstraint("organization_id"),
        *(
            CheckConstraint(f"{column} BETWEEN {low} AND {high}", name=f"{column}_bounds")
            for column, (low, high) in BOUNDS.items()
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    # Per arm: impressions, and conversions (or clicks for a traffic objective).
    min_impressions: Mapped[int] = mapped_column(Integer)
    min_conversions: Mapped[int] = mapped_column(Integer)
    min_clicks: Mapped[int] = mapped_column(Integer)
    # No change to the same thing within this many hours, unless it is a safety pause.
    cooling_off_hours: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


# insufficient_data: the gate failed (or nothing could be scored), nothing is proposed;
# hold: keep the campaign as it is; change: another candidate won.
DECISION_KINDS: Final = ("insufficient_data", "hold", "change")
CANDIDATE_NAMES: Final = ("keep", "scale_down", "scale_up", "pause", "swap")
# proposed → requested (8.4.1) → executed → evaluated (8.2.3); rejected; superseded.
DECISION_STATUSES: Final = (
    "proposed",
    "requested",
    "executed",
    "evaluated",
    "rejected",
    "superseded",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class OptimizationDecision(IdMixin, TimestampMixin, Base):
    __tablename__ = "optimization_decision"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "weight_set_id"],
            ["objective_weight_set.organization_id", "objective_weight_set.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("kind", DECISION_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", DECISION_STATUSES), name="status_valid"),
        CheckConstraint(f"chosen IS NULL OR {_in('chosen', CANDIDATE_NAMES)}", name="chosen_valid"),
        CheckConstraint(
            f"challenger IS NULL OR {_in('challenger', CANDIDATE_NAMES)}",
            name="challenger_valid",
        ),
        CheckConstraint("(kind = 'insufficient_data') = (chosen IS NULL)", name="chosen_given"),
        CheckConstraint("kind <> 'hold' OR chosen = 'keep'", name="hold_keeps"),
        CheckConstraint("kind <> 'change' OR chosen <> 'keep'", name="change_changes"),
        CheckConstraint("streak >= 0 AND (challenger IS NULL) = (streak = 0)", name="streak_valid"),
        CheckConstraint("char_length(btrim(rationale)) >= 10", name="rationale_stated"),
        CheckConstraint("jsonb_typeof(candidates) = 'array'", name="candidates_list"),
        CheckConstraint("jsonb_typeof(data_refs) = 'array'", name="data_refs_list"),
        CheckConstraint("jsonb_typeof(gate) = 'object'", name="gate_object"),
        CheckConstraint("jsonb_typeof(inputs) = 'object'", name="inputs_object"),
        CheckConstraint("jsonb_typeof(method_versions) = 'object'", name="methods_object"),
        CheckConstraint(
            "expected_outcome IS NULL OR jsonb_typeof(expected_outcome) = 'object'",
            name="expected_object",
        ),
        CheckConstraint(
            "kind = 'insufficient_data' OR expected_outcome IS NOT NULL",
            name="expected_given",
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        Index("ix_optimization_decision_campaign", "ad_campaign_id", "evaluated_at"),
        Index("ix_optimization_decision_brand", "organization_id", "brand_id", "evaluated_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    ad_campaign_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    # [{"name", "status": scored|excluded|skipped, "score", "kpis", "floors", "reason"}].
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # The choice after hysteresis (None when nothing is proposed).
    chosen: Mapped[str | None] = mapped_column(String(12))
    # The candidate that beat keep by the margin this time, and how many evaluations in a
    # row it has (hysteresis: it is chosen on the second).
    challenger: Mapped[str | None] = mapped_column(String(12))
    streak: Mapped[int] = mapped_column(Integer, default=0)
    rationale: Mapped[str] = mapped_column(String(2000))
    # Why nothing could be proposed, or what was not scored: [{"code", "message"}].
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # observation:<id>, ad_campaign:<id>, objective_weight_set:<id>.
    data_refs: Mapped[list[str]] = mapped_column(JSONB)
    weight_set_id: Mapped[UUID | None]
    weights_version: Mapped[int | None] = mapped_column(Integer)
    # The sufficiency gate's result, as it was (gates.GateResult).
    gate: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # {"decision_score": "decision_score@1", "sufficiency_gate": ..., "interval": ...}.
    method_versions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Everything it was scored over (scoring.Inputs): replaying it gives the same result.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    expected_outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    observed_outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    action_request_id: Mapped[UUID | None]
    data_realm: Mapped[str] = mapped_column(String(10))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluated_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
