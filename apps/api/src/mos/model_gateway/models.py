"""``model_usage``: the cost ledger (DATABASE_SCHEMA.md, COST_MODEL.md). One append-only row
per provider attempt, including failed ones, priced with the stored price-table version.
Prompts and answers are not stored here (logging with redaction is backlog 2.1.5)."""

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
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, brand_fk

USAGE_STATUSES = ("succeeded", "refused", "invalid", "failed", "rejected")
QUOTA_PERIODS = ("day", "month")
REQUESTER_TYPES = ("user", "agent", "system")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ModelUsage(IdMixin, Base):
    __tablename__ = "model_usage"
    __table_args__ = (
        brand_fk(),
        CheckConstraint(_in("status", USAGE_STATUSES), name="status_valid"),
        CheckConstraint(_in("requested_by_type", REQUESTER_TYPES), name="requester_valid"),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cache_write_5m_tokens >= 0"
            " AND cache_write_1h_tokens >= 0 AND cache_read_tokens >= 0",
            name="tokens_not_negative",
        ),
        CheckConstraint("cost_nanos >= 0", name="cost_not_negative"),
        CheckConstraint("attempt >= 1", name="attempt_positive"),
        # An error kind exactly when there is no usable answer (invalid: schema_mismatch).
        CheckConstraint(
            "(status IN ('failed', 'rejected', 'invalid')) = (error_kind IS NOT NULL)",
            name="error_iff_failed",
        ),
        Index("ix_model_usage_org_created", "organization_id", "created_at"),
        # Target of model_transcript's composite FK (same organization guaranteed).
        UniqueConstraint("organization_id", "id"),
    )

    # Indexed with created_at below (ledger reads are per organization and period).
    organization_id: Mapped[UUID]
    brand_id: Mapped[UUID | None]
    # Groups the attempts of one Gateway.generate call.
    generation_id: Mapped[UUID] = mapped_column(index=True)
    attempt: Mapped[int] = mapped_column(SmallInteger)
    task_type: Mapped[str] = mapped_column(String(60))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(100))
    effort: Mapped[str] = mapped_column(String(10))
    routing_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(String(300))
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    refusal_category: Mapped[str | None] = mapped_column(String(40))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_5m_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_1h_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # Billionths of the currency's major unit (ADR-018); exact for every published price.
    cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3))
    price_version: Mapped[int] = mapped_column(Integer)
    provider_request_id: Mapped[str | None] = mapped_column(String(120))
    latency_ms: Mapped[int] = mapped_column(Integer)
    requested_by_type: Mapped[str] = mapped_column(String(20))
    requested_by_ref: Mapped[str | None] = mapped_column(String(200))
    # What the cost is attributed to (types.Attribution, backlog 2.7.1); NULL: unattributed.
    department: Mapped[str | None] = mapped_column(String(40))
    agent_ref: Mapped[str | None] = mapped_column(String(80))
    task_id: Mapped[UUID | None]
    workflow_instance_id: Mapped[UUID | None]
    workflow_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelQuota(IdMixin, Base):
    """An organization's model spend limit for a period (backlog 2.1.3). Append-only: the
    newest row per period is the limit, earlier rows are its history."""

    __tablename__ = "model_quota"
    __table_args__ = (
        CheckConstraint(_in("period", QUOTA_PERIODS), name="period_valid"),
        CheckConstraint("limit_minor >= 0", name="limit_not_negative"),
        CheckConstraint("char_length(currency) = 3", name="currency_code"),
        Index("ix_model_quota_org_period", "organization_id", "period", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organization.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(10))
    # Minor units of the currency (cents for USD). 0 turns model calls off.
    limit_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    reason: Mapped[str] = mapped_column(String(500))
    set_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelTranscript(IdMixin, Base):
    """What one attempt sent and received, redacted (backlog 2.1.5, ``redaction.py``).
    Append-only for the app; kept 18 months (DATABASE_SCHEMA.md §4)."""

    __tablename__ = "model_transcript"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "usage_id"],
            ["model_usage.organization_id", "model_usage.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("usage_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID | None]
    usage_id: Mapped[UUID]
    system: Mapped[str] = mapped_column(Text)
    # [{"role": "user" | "assistant", "text": ...}], as sent.
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # None when the provider gave no answer (outage, rejected request).
    answer: Mapped[str | None] = mapped_column(Text)
    # Tools the answer called: [{"id", "name", "arguments" (redacted JSON text)}].
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    structured: Mapped[bool]
    # Replacements by kind, e.g. {"email": 2}.
    redactions: Mapped[dict[str, int]] = mapped_column(JSONB)
    redaction_version: Mapped[int] = mapped_column(SmallInteger)
    # A text was longer than the stored limit and was cut.
    truncated: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
