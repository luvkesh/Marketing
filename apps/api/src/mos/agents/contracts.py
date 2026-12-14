"""Typed agent inputs and outputs, by ``<name>@<version>``. A contract never changes once an
agent version uses it; a new shape is a new contract version."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Confidence = Literal["low", "medium", "high"]


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- d10.data_analyst ----------------------------------------------------------------------


class CalculationSummary(_Contract):
    calculation_id: UUID
    kpi_key: str
    # The exact decimal string, or None when unavailable (missing is never zero).
    value: str | None
    classification: str
    unit: str
    period_start: date
    period_end: date
    unavailable_reason: str | None = None


class AnalysisRequest(_Contract):
    question: str = Field(min_length=3, max_length=500)
    calculations: list[CalculationSummary] = Field(min_length=1, max_length=50)


class Finding(_Contract):
    statement: str = Field(min_length=3, max_length=400)
    # Every number in the statement must come from one of these (numeric-claim guard).
    calculation_ids: list[UUID] = Field(min_length=1, max_length=10)


class AnalysisNarrative(_Contract):
    summary: str = Field(min_length=3, max_length=800)
    findings: list[Finding] = Field(max_length=8)
    caveats: list[str] = Field(default_factory=list, max_length=8)
    confidence: Confidence


# --- d5.brand_guardian ---------------------------------------------------------------------


class BrandReviewRequest(_Contract):
    content: str = Field(min_length=1, max_length=20_000)
    channel: str | None = None
    guidelines: list[str] = Field(max_length=100)
    approved_claims: list[str] = Field(max_length=200)
    banned_terms: list[str] = Field(default_factory=list, max_length=200)


class Issue(_Contract):
    severity: Literal["blocking", "major", "minor"]
    rule: str = Field(max_length=200)
    excerpt: str = Field(max_length=500)
    suggestion: str = Field(max_length=500)


class BrandReview(_Contract):
    verdict: Literal["pass", "revise", "reject"]
    issues: list[Issue] = Field(max_length=30)
    confidence: Confidence


# --- cmo.planner ---------------------------------------------------------------------------


class ObjectiveSummary(_Contract):
    key: str
    name: str
    # Normalized weight in percent (objectives module).
    weight: str


class PlanningRequest(_Contract):
    brand_name: str = Field(max_length=200)
    objectives: list[ObjectiveSummary] = Field(min_length=1, max_length=20)
    horizon_days: int = Field(ge=1, le=92)
    constraints: list[str] = Field(default_factory=list, max_length=30)


class ProposedTask(_Contract):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,79}$")
    agent_id: str
    title: str = Field(max_length=200)
    depends_on: list[str] = Field(default_factory=list, max_length=10)


class TaskGraphProposal(_Contract):
    summary: str = Field(max_length=1_000)
    tasks: list[ProposedTask] = Field(min_length=1, max_length=20)


CONTRACTS: dict[str, type[BaseModel]] = {
    "data_analyst.request@1": AnalysisRequest,
    "data_analyst.narrative@1": AnalysisNarrative,
    "brand_guardian.request@1": BrandReviewRequest,
    "brand_guardian.review@1": BrandReview,
    "cmo.planning_request@1": PlanningRequest,
    "cmo.task_graph@1": TaskGraphProposal,
}
