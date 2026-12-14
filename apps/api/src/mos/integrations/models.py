"""``integration_account``: one platform account connected to a brand.

The row holds no credentials: a real platform's sign-in is sealed in
``integration_credential`` (mos.vault); simulated accounts need none. Rows are revoked,
never deleted, so history and audit stay intact.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

ACCOUNT_STATUSES = ("connected", "expired", "error", "revoked")


class IntegrationAccount(IdMixin, TimestampMixin, Base):
    __tablename__ = "integration_account"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
        ),
        UniqueConstraint("organization_id", "brand_id", "platform", "account_ref"),
        # The sign-in it reads with, in the same organization (mos.vault).
        ForeignKeyConstraint(
            ["organization_id", "credential_id"],
            ["integration_credential.organization_id", "integration_credential.id"],
            name="fk_integration_account_credential",
        ),
        CheckConstraint(
            "status IN ('connected', 'expired', 'error', 'revoked')", name="status_valid"
        ),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("(status = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_has_time"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(40))
    account_ref: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    data_realm: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20))
    # Measurement source its synced numbers are stored under (connectors that read).
    data_source_id: Mapped[UUID | None]
    # The platform sign-in (sealed in the vault) it is reached with; None for simulated
    # accounts and once revoked.
    credential_id: Mapped[UUID | None]
    connected_by: Mapped[UUID]
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    connect_action_id: Mapped[UUID]
    revoked_by: Mapped[UUID | None]
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_action_id: Mapped[UUID | None]
    last_error: Mapped[str | None] = mapped_column(String(500))
