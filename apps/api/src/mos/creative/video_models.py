"""Video jobs (OD-16): a person asks for a short clip, which a provider makes over minutes.

One ``video_job`` row per request: what was asked (``request``: prompt, aspect ratio,
seconds, resolution, loop, the start frame's asset version), its key (``inputs_hash``), the
asset it becomes a version of, and how it went: ``queued`` → ``running`` (the provider's
job id in ``provider_job``) → ``succeeded`` (``asset_version_id``) or ``failed``,
``rejected``, ``unavailable`` or ``over_budget`` with the reason. ``cost_nanos`` is what the
video costs once made; it is billed in the model ledger only then. A brand has at most one
open job with the same key.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, brand_fk

JOB_STATUSES = (
    "queued",
    "running",
    "succeeded",
    "failed",
    "rejected",
    "unavailable",
    "over_budget",
)
OPEN_STATUSES = ("queued", "running")
ACTOR_TYPES = ("user", "agent", "system")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class VideoJob(IdMixin, Base):
    __tablename__ = "video_job"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
        ),
        CheckConstraint(_in("status", JOB_STATUSES), name="status_valid"),
        CheckConstraint(_in("requested_by_type", ACTOR_TYPES), name="actor_valid"),
        CheckConstraint("cost_nanos >= 0", name="cost_not_negative"),
        CheckConstraint(
            "(status = 'succeeded') = (asset_version_id IS NOT NULL)", name="made_names_version"
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded') OR error_kind IS NOT NULL",
            name="refusal_has_reason",
        ),
        CheckConstraint("status <> 'running' OR provider_job IS NOT NULL", name="running_has_job"),
        Index(
            "uq_video_job_brand_open_inputs",
            "brand_id",
            "inputs_hash",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_video_job_brand_created", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    asset_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(20))
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    inputs_hash: Mapped[str] = mapped_column(String(64))
    max_cost_nanos: Mapped[int | None] = mapped_column(BigInteger)
    provider: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(100))
    provider_job: Mapped[str | None] = mapped_column(String(400))
    generation_id: Mapped[UUID | None]
    start_attempts: Mapped[int] = mapped_column(default=0)
    cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3))
    price_version: Mapped[int | None]
    error_kind: Mapped[str | None] = mapped_column(String(40))
    error_detail: Mapped[str | None] = mapped_column(String(300))
    asset_version_id: Mapped[UUID | None]
    requested_by_type: Mapped[str] = mapped_column(String(10))
    requested_by_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
