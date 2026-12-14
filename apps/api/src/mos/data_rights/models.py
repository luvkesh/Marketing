from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin


class DataExport(IdMixin, TimestampMixin, Base):
    """One export of everything an organization holds (backlog 1.7.2).

    Queued when an owner asks, built by the worker into one ZIP in object storage, ready to
    download for 7 days, then expired (the bucket deletes the file). Kept, never deleted.
    """

    __tablename__ = "data_export"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'ready', 'failed')", name="status_valid"),
        CheckConstraint(
            "(status = 'ready') = (storage_key IS NOT NULL AND sha256 IS NOT NULL"
            " AND size_bytes IS NOT NULL AND expires_at IS NOT NULL)",
            name="ready_has_file",
        ),
        # One export at a time per organization.
        Index(
            "uq_data_export_open",
            "organization_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    storage_key: Mapped[str | None] = mapped_column(String(300))
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # Rows exported per table: {"brand": 2, ...}.
    tables: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrgDeletion(IdMixin, TimestampMixin, Base):
    """A request to delete an organization (backlog 1.7.2, DATABASE_SCHEMA.md §5 retention).

    An owner schedules it; the organization is paused at once and its data is purged once
    ``purge_after`` passes (30 days), unless an owner cancels first. The row and the audit
    log outlive the purge, so the deletion stays traceable. Kept, never deleted.
    """

    __tablename__ = "org_deletion"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'cancelled', 'purging', 'purged')", name="status_valid"
        ),
        CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL)",
            name="cancelled_has_who",
        ),
        CheckConstraint("(status = 'purged') = (purged_at IS NOT NULL)", name="purged_has_time"),
        # One open request per organization.
        Index(
            "uq_org_deletion_open",
            "organization_id",
            unique=True,
            postgresql_where=text("status IN ('scheduled', 'purging')"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    reason: Mapped[str | None] = mapped_column(String(500))
    purge_after: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
