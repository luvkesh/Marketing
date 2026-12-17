"""Governance storage (DATABASE_SCHEMA.md §2.2).

- ``platform_pause``: the operator's global pause. Not tenant data; the app role can only
  read it, and it is set with ``mos pause-global`` (SECURITY_AND_GOVERNANCE.md §4).
- ``pause_switch``: tenant pauses at org, brand, department, channel or campaign scope.
  Released, never deleted.
- ``autonomy_setting``: versioned autonomy levels. A change adds a row and marks the old one
  superseded. No row means L1. Set by a person (``set_by``), or by the system when it
  demotes a level (``set_by_type`` ``system``, backlog 8.4.2).
- ``autonomy_demotion``: one per incident that demoted autonomy (AUTONOMY_POLICY.md §7),
  unique per trigger, with the places it lowered. Append-only.
- ``action_request``: every gateway decision with its reasons, append-only. The idempotency
  key is unique per organization.
- ``action_execution``: one row per redeemed execution token. The unique request id makes
  every token single-use; the row then records the platform's answer and whether it was
  verified ("published means verified").
- ``policy_set``: the organization's policy rules (policy.py), versioned as a whole so a
  decision names exactly the rules it saw. A change adds a version and supersedes the
  current one; only ``superseded_at`` can be updated.
- ``approval``: one per ``needs_approval`` decision, bound to the request's payload hash.
  Pending until a person decides, it expires or a changed payload voids it. The app role may
  update only the decision columns, so the binding cannot be rewritten.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin
from mos.governance.catalog import DEPARTMENTS

PAUSE_SCOPES = ("org", "brand", "department", "channel", "campaign")
DECISIONS = ("allow", "needs_approval", "deny")
EXECUTION_STATUSES = ("executing", "succeeded", "failed", "unknown")
# "pause": an active pause asking for a safety action itself (backlog 7.8.1).
# "budget": a hard budget its spend reached, pausing the campaigns under it (7.5.2).
REQUESTER_TYPES = ("user", "agent", "pause", "budget")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired", "void")
SETTERS = ("user", "system")
# What demotes autonomy by one level (AUTONOMY_POLICY.md §7, backlog 8.4.2).
DEMOTION_TRIGGERS = (
    "policy_incident",
    "spend_discrepancy",
    "negative_outcomes",
    "integration_anomaly",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _optional_brand_fk() -> ForeignKeyConstraint:
    # MATCH SIMPLE: checked only when brand_id is set; org-wide rows leave it NULL.
    return ForeignKeyConstraint(
        ["organization_id", "brand_id"], ["brand.organization_id", "brand.id"], ondelete="CASCADE"
    )


class PlatformPause(IdMixin, Base):
    __tablename__ = "platform_pause"

    reason: Mapped[str] = mapped_column(String(500))
    actor: Mapped[str] = mapped_column(String(200))
    activated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[str | None] = mapped_column(String(200))
    release_reason: Mapped[str | None] = mapped_column(String(500))


class PauseSwitch(IdMixin, Base):
    __tablename__ = "pause_switch"
    __table_args__ = (
        _optional_brand_fk(),
        CheckConstraint(_in("scope_type", PAUSE_SCOPES), name="scope_valid"),
        CheckConstraint(
            "(scope_type = 'org' AND brand_id IS NULL AND scope_key IS NULL)"
            " OR (scope_type = 'brand' AND brand_id IS NOT NULL AND scope_key IS NULL)"
            " OR (scope_type IN ('department', 'channel') AND scope_key IS NOT NULL)"
            " OR (scope_type = 'campaign' AND brand_id IS NOT NULL AND scope_key IS NOT NULL)",
            name="scope_shape",
        ),
        CheckConstraint(
            f"scope_type <> 'department' OR {_in('scope_key', DEPARTMENTS)}",
            name="department_valid",
        ),
        CheckConstraint("(released_at IS NULL) = (released_by IS NULL)", name="release_complete"),
        Index("ix_pause_switch_active", "organization_id", postgresql_where="released_at IS NULL"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID | None]
    scope_type: Mapped[str] = mapped_column(String(20))
    scope_key: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(500))
    activated_by: Mapped[UUID]
    activated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    released_by: Mapped[UUID | None]
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(500))
    # Also pause the platform's campaigns under it (backlog 7.8.1): each active paid campaign
    # in its scope gets an ``ads.pause`` asked by the pause itself. Releasing resumes nothing.
    pause_platform: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class AutonomySetting(IdMixin, Base):
    __tablename__ = "autonomy_setting"
    __table_args__ = (
        _optional_brand_fk(),
        CheckConstraint("level BETWEEN 1 AND 5", name="level_range"),
        CheckConstraint(
            f"department IS NULL OR {_in('department', DEPARTMENTS)}", name="department_valid"
        ),
        CheckConstraint(_in("set_by_type", SETTERS), name="set_by_type_valid"),
        CheckConstraint("(set_by_type = 'user') = (set_by IS NOT NULL)", name="set_by_given"),
        Index(
            "ix_autonomy_setting_current",
            "organization_id",
            postgresql_where="superseded_at IS NULL",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    # NULL means "any": brand, department, channel and action type narrow the scope.
    brand_id: Mapped[UUID | None]
    department: Mapped[str | None] = mapped_column(String(40))
    channel: Mapped[str | None] = mapped_column(String(40))
    action_type: Mapped[str | None] = mapped_column(String(60))
    level: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(500))
    # The person who set it; NULL when the system demoted it (``set_by_type`` ``system``).
    set_by: Mapped[UUID | None]
    set_by_type: Mapped[str] = mapped_column(String(10), default="user", server_default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutonomyDemotion(IdMixin, Base):
    __tablename__ = "autonomy_demotion"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            ondelete="CASCADE",
        ),
        # Once per incident: the same trigger never demotes twice.
        UniqueConstraint("organization_id", "trigger_kind", "trigger_ref"),
        CheckConstraint(_in("trigger_kind", DEMOTION_TRIGGERS), name="trigger_valid"),
        CheckConstraint("jsonb_typeof(evidence) = 'array'", name="evidence_list"),
        CheckConstraint("jsonb_typeof(changes) = 'array'", name="changes_list"),
        Index("ix_autonomy_demotion_brand_created", "organization_id", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    trigger_kind: Mapped[str] = mapped_column(String(30))
    # The record that triggered it, as ``<entity>:<id>`` (an action request, a spend check,
    # an ad decision, an outbox event).
    trigger_ref: Mapped[str] = mapped_column(String(200))
    # Every record it rests on, as ``<entity>:<id>``.
    evidence: Mapped[list[str]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(500))
    # One entry per place: department, channel, action_type, before, after and the new
    # setting's id. Empty when every place was already at L1.
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionRequest(IdMixin, Base):
    __tablename__ = "action_request"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "id"),
        CheckConstraint(_in("decision", DECISIONS), name="decision_valid"),
        CheckConstraint(_in("requester_type", REQUESTER_TYPES), name="requester_valid"),
        CheckConstraint(
            "(estimated_cost_minor IS NULL) = (currency IS NULL)", name="cost_has_currency"
        ),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "estimated_cost_minor IS NULL OR estimated_cost_minor >= 0", name="cost_positive"
        ),
        Index("ix_action_request_brand_created", "organization_id", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    requester_type: Mapped[str] = mapped_column(String(10))
    # A user id, or an agent definition id such as "d8.media_buyer@3".
    requester_ref: Mapped[str] = mapped_column(String(200))
    department: Mapped[str] = mapped_column(String(40))
    channel: Mapped[str | None] = mapped_column(String(40))
    action_type: Mapped[str] = mapped_column(String(60))
    target_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payload_hash: Mapped[str] = mapped_column(String(64))
    estimated_cost_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    decision: Mapped[str] = mapped_column(String(20))
    reasons: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    autonomy_level: Mapped[int | None] = mapped_column(Integer)
    policy_version: Mapped[str] = mapped_column(String(40))
    # What dry-run policy rules would have done (step, code, message); never applied.
    policy_dry_run: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    workflow_id: Mapped[str | None] = mapped_column(String(200))
    task_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionExecution(IdMixin, Base):
    __tablename__ = "action_execution"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        # One execution per request, or one per batch of a batched action type.
        UniqueConstraint("action_request_id", "batch"),
        CheckConstraint("batch >= 0", name="batch_valid"),
        CheckConstraint(_in("status", EXECUTION_STATUSES), name="status_valid"),
        CheckConstraint(
            "(status = 'executing') = (finished_at IS NULL)", name="finished_when_done"
        ),
        CheckConstraint("status <> 'succeeded' OR verified IS NOT NULL", name="success_checked"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    action_request_id: Mapped[UUID]
    # 0, or the batch number (from 1) of a batched action type.
    batch: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20))
    platform_ref: Mapped[str | None] = mapped_column(String(300))
    verified: Mapped[bool | None] = mapped_column(Boolean)
    verification_detail: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(String(500))
    raw_storage_key: Mapped[str | None] = mapped_column(String(500))
    raw_sha256: Mapped[str | None] = mapped_column(String(64))
    started_by_type: Mapped[str] = mapped_column(String(20))
    started_by_ref: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicySet(IdMixin, Base):
    __tablename__ = "policy_set"
    __table_args__ = (
        UniqueConstraint("organization_id", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index(
            "ix_policy_set_current",
            "organization_id",
            unique=True,
            postgresql_where="superseded_at IS NULL",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    version: Mapped[int] = mapped_column(Integer)
    # A validated ``policy.RuleSet``.
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Approval(IdMixin, Base):
    __tablename__ = "approval"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        UniqueConstraint("action_request_id"),
        CheckConstraint(_in("status", APPROVAL_STATUSES), name="status_valid"),
        CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name="decided_when_final"),
        # A person approves or rejects; expiry and voiding are the system's.
        CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_by IS NOT NULL)",
            name="person_decides",
        ),
        CheckConstraint(
            "status NOT IN ('rejected', 'void') OR comment IS NOT NULL", name="reason_given"
        ),
        Index(
            "ix_approval_pending",
            "organization_id",
            "brand_id",
            "expires_at",
            postgresql_where="status = 'pending'",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    action_request_id: Mapped[UUID]
    # The permission a person needs to decide it.
    required_permission: Mapped[str] = mapped_column(String(60))
    # The request's payload hash when it was decided: the approval covers only that content.
    payload_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
