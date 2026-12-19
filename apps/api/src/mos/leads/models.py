"""CRM syncs (growth backlog EG.5 part 2): a person sends the brand's scored leads to its
HubSpot or Zoho CRM. One sync is one ``integration.crm_sync`` action through the Action
Gateway and one upsert of at most 100 contacts; each contact's outcome is kept."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# HubSpot batch operations and Zoho's upsert both take at most 100 records a call.
MAX_RECORDS = 100
MAX_ATTEMPTS = 3
SYNC_STATUSES = ("queued", "awaiting_approval", "done", "partial", "unknown", "failed")
SYNC_FINAL = ("done", "partial", "failed")
RECORD_STATUSES = ("pending", "synced", "failed", "unknown")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CrmSync(IdMixin, TimestampMixin, Base):
    __tablename__ = "crm_sync"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
        ),
        CheckConstraint(_in("status", SYNC_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint(f"records BETWEEN 1 AND {MAX_RECORDS}", name="records_range"),
        CheckConstraint(
            "synced >= 0 AND failed >= 0 AND synced + failed <= records", name="counts"
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'unknown', 'partial') OR reason IS NOT NULL",
            name="says_why",
        ),
        CheckConstraint(
            "status NOT IN ('done', 'partial') OR verified_at IS NOT NULL",
            name="done_is_verified",
        ),
        CheckConstraint(f"attempts BETWEEN 0 AND {MAX_ATTEMPTS}", name="attempts_range"),
        CheckConstraint("min_score BETWEEN 0 AND 100", name="min_score_range"),
        Index("ix_crm_sync_brand", "brand_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    integration_account_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(40))
    # The rule the scores came from and the lowest score sent.
    rule: Mapped[str] = mapped_column(String(40))
    min_score: Mapped[int] = mapped_column(SmallInteger)
    records: Mapped[int] = mapped_column(Integer)
    synced: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer)
    action_request_id: Mapped[UUID | None]
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(1000))
    data_realm: Mapped[str] = mapped_column(String(10))
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


class CrmSyncRecord(IdMixin, TimestampMixin, Base):
    """One contact in one sync: the score sent and what the CRM answered. Never the
    address: the connector reads it from the contact for the one call."""

    __tablename__ = "crm_sync_record"
    __table_args__ = (
        UniqueConstraint("sync_id", "contact_id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "sync_id"],
            ["crm_sync.organization_id", "crm_sync.brand_id", "crm_sync.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", RECORD_STATUSES), name="status_valid"),
        CheckConstraint("status <> 'synced' OR crm_ref IS NOT NULL", name="synced_has_ref"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        Index("ix_crm_sync_record_contact", "contact_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    sync_id: Mapped[UUID]
    contact_id: Mapped[UUID]
    score: Mapped[int] = mapped_column(SmallInteger)
    band: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10))
    crm_ref: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(String(500))
