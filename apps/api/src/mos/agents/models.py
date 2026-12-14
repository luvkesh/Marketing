"""``agent_execution``: one row per agent run (AGENT_ARCHITECTURE.md §6 step 5). Written once,
when the run ends, and never changed. The input is kept only as a hash; the output is the
validated contract instance."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, brand_fk

# succeeded: a validated output. escalated: handed to ``escalated_to`` (invalid output, a
# refusal, or the cost limit). failed: no answer (model unavailable, request rejected).
# blocked: not run (the organization's model spend quota).
EXECUTION_STATUSES = ("succeeded", "escalated", "failed", "blocked")
EXECUTION_REASONS = (
    "invalid_output",
    "refused",
    "over_budget",
    "unavailable",
    "rejected",
    "quota_exceeded",
    "step_limit",
    "validation_failed",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class AgentExecution(IdMixin, Base):
    __tablename__ = "agent_execution"
    __table_args__ = (
        brand_fk(),
        # Lets tenant tables name an execution with a composite FK (calendar revisions).
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "task_id"], ["task.organization_id", "task.id"], ondelete="CASCADE"
        ),
        CheckConstraint(_in("status", EXECUTION_STATUSES), name="status_valid"),
        CheckConstraint(_in("reason", EXECUTION_REASONS), name="reason_valid"),
        CheckConstraint("(status = 'succeeded') = (reason IS NULL)", name="reason_iff_not_ok"),
        # The output is kept when it succeeded, and for the reviewer when checks blocked it.
        CheckConstraint(
            "(status = 'succeeded' OR reason = 'validation_failed') = (output IS NOT NULL)",
            name="output_iff_ok",
        ),
        CheckConstraint(
            "(status = 'escalated') = (escalated_to IS NOT NULL)", name="target_iff_escalated"
        ),
        CheckConstraint("cost_nanos >= 0 AND cost_limit_nanos > 0", name="costs_valid"),
        CheckConstraint("agent_version >= 1", name="version_positive"),
        CheckConstraint("steps >= 0 AND steps <= 50", name="steps_valid"),
        CheckConstraint(
            "(runtime_template = 'hybrid') = (checks IS NOT NULL)", name="checks_iff_hybrid"
        ),
        Index("ix_agent_execution_org_created", "organization_id", "created_at"),
        Index("ix_agent_execution_org_agent", "organization_id", "agent_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organization.id", ondelete="CASCADE"))
    brand_id: Mapped[UUID | None]
    # The workflow task this run worked on, when a workflow started it.
    task_id: Mapped[UUID | None]
    agent_id: Mapped[str] = mapped_column(String(70))
    agent_version: Mapped[int] = mapped_column(Integer)
    # The definition's registry fingerprint: exactly which prompt and limits ran.
    definition_hash: Mapped[str] = mapped_column(String(64))
    runtime_template: Mapped[str] = mapped_column(String(20))
    runtime_version: Mapped[int] = mapped_column(SmallInteger)
    input_contract: Mapped[str] = mapped_column(String(80))
    output_contract: Mapped[str] = mapped_column(String(80))
    # SHA-256 of the input's contract JSON; the input itself is not stored here.
    input_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(40))
    # Another agent id or human.<role>.
    escalated_to: Mapped[str | None] = mapped_column(String(80))
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The last model gateway call (model_usage.generation_id); None when nothing was called.
    generation_id: Mapped[UUID | None]
    # Every model gateway call of the run, in order (one per step of a tool loop).
    generation_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'::uuid[]")
    )
    steps: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    # Deterministic output checks (validation.py): {"version", "issues": [{code, severity,
    # path, detail}]}.
    validation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("""'{"version": 1, "issues": []}'::jsonb""")
    )
    # Hybrid template (hybrid.py): {"version", "findings": [the deterministic issues, in the
    # output contract's shape], "changes": [what merging them changed]}. None otherwise.
    checks: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The tools the model called, in order: tool, outcome (ok, refused, invalid_arguments,
    # error), and for ok calls ms and truncated. Never the arguments or results.
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    cost_nanos: Mapped[int] = mapped_column(BigInteger)
    cost_limit_nanos: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    # The recorded cost passed the limit (the gateway's prompt bound was wrong).
    over_limit: Mapped[bool]
    latency_ms: Mapped[int] = mapped_column(Integer)
    requested_by_type: Mapped[str] = mapped_column(String(20))
    requested_by_ref: Mapped[str | None] = mapped_column(String(200))
    trace_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
