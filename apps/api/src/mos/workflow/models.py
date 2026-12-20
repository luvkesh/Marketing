from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from mos.core.db import Base, IdMixin, brand_fk
from mos.workflow.state_machine import STATES

TRIGGER_TYPES = ("schedule", "event", "manual", "api")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class _Stateful:
    state: Mapped[str] = mapped_column(String(30))
    # The state to return to when a hold (blocked, paused) is lifted.
    held_from: Mapped[str | None] = mapped_column(String(30))
    state_reason: Mapped[str | None] = mapped_column(String(500))
    # Who created it: "<actor_type>:<actor_id>". A reviewer must be someone else.
    created_by: Mapped[str] = mapped_column(String(200))
    # Optimistic concurrency: two writers cannot both move the same item.
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:  # noqa: N805 (a class-level directive)
        return {"version_id_col": cls.__table__.c.version, "eager_defaults": True}  # type: ignore[attr-defined]


class WorkflowInstance(_Stateful, IdMixin, Base):
    __tablename__ = "workflow_instance"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "parent_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("state", STATES), name="state_valid"),
        CheckConstraint(f"held_from IS NULL OR {_in('held_from', STATES)}", name="held_valid"),
        CheckConstraint(_in("trigger_type", TRIGGER_TYPES), name="trigger_valid"),
        Index("ix_workflow_instance_brand_state", "organization_id", "brand_id", "state"),
    )

    organization_id: Mapped[UUID]
    brand_id: Mapped[UUID]
    definition_key: Mapped[str] = mapped_column(String(80))
    definition_version: Mapped[int] = mapped_column(Integer)
    temporal_workflow_id: Mapped[str | None] = mapped_column(String(300), unique=True)
    trigger_type: Mapped[str] = mapped_column(String(20))
    trigger_ref: Mapped[str | None] = mapped_column(String(200))
    parent_id: Mapped[UUID | None]


class Task(_Stateful, IdMixin, Base):
    __tablename__ = "task"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("workflow_instance_id", "key"),
        ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("state", STATES), name="state_valid"),
        CheckConstraint(f"held_from IS NULL OR {_in('held_from', STATES)}", name="held_valid"),
        CheckConstraint("depth BETWEEN 1 AND 6", name="depth_range"),
        CheckConstraint("revisions >= 0", name="revisions_not_negative"),
        CheckConstraint("(input IS NULL) = (input_contract IS NULL)", name="input_with_contract"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    workflow_instance_id: Mapped[UUID]
    # Unique within its workflow, e.g. "write-caption".
    key: Mapped[str] = mapped_column(String(80))
    # The agent definition that does the work ("d4.copywriter@2"), when an agent does it.
    agent_key: Mapped[str | None] = mapped_column(String(120))
    # 1 + the deepest task it depends on.
    depth: Mapped[int] = mapped_column(SmallInteger)
    revisions: Mapped[int] = mapped_column(SmallInteger, default=0)
    # What the agent works on, validated against its input contract when the task was added.
    # Stored here so workflow inputs and Temporal history carry ids, not company content.
    input: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    input_contract: Mapped[str | None] = mapped_column(String(80))


class TaskDependency(Base):
    __tablename__ = "task_dependency"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "task_id"], ["task.organization_id", "task.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "depends_on_task_id"],
            ["task.organization_id", "task.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("task_id <> depends_on_task_id", name="not_self"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    task_id: Mapped[UUID] = mapped_column(primary_key=True)
    depends_on_task_id: Mapped[UUID] = mapped_column(primary_key=True)
