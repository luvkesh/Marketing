"""``integration_account``: one platform account connected to a brand; ``integration_sign_in``:
one person's sign-in with a platform, while they choose which accounts to connect.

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
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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
        # Target of brand-scoped references (publication).
        UniqueConstraint("organization_id", "brand_id", "id"),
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
        CheckConstraint(
            "jsonb_typeof(tracked_urls) = 'array' AND jsonb_array_length(tracked_urls) <= 50",
            name="tracked_urls_list",
        ),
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
    # Pages of the account's site its reads cover beside the site itself, as HTTPS URLs
    # (a Core Web Vitals account's tracked pages, backlog 6.3.1).
    tracked_urls: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )


SIGN_IN_STATUSES = ("started", "signed_in", "failed", "expired")


class IntegrationSignIn(IdMixin, TimestampMixin, Base):
    """One person's sign-in with a platform, from the redirect to choosing accounts.

    Started: the person was sent to the provider with a single-use ``state`` (only its hash
    is kept) and a PKCE verifier. Signed in: the code was exchanged, the grant sealed in
    the vault, and the accounts it reaches listed; the person connects some of them before
    ``expires_at``. A sign-in no account was connected from is deleted from the vault when
    it expires.
    """

    __tablename__ = "integration_sign_in"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "credential_id"],
            ["integration_credential.organization_id", "integration_credential.id"],
            name="fk_integration_sign_in_credential",
        ),
        CheckConstraint(
            "status IN ('started', 'signed_in', 'failed', 'expired')", name="status_valid"
        ),
        CheckConstraint(
            "(status = 'started') = (code_verifier IS NOT NULL)", name="verifier_only_while_started"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    platform: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    started_by: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(20))
    state_hash: Mapped[str] = mapped_column(String(64))
    # Cleared once used: it is only worth anything with the code, for a few minutes.
    code_verifier: Mapped[str | None] = mapped_column(String(128))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(300)))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    signed_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credential_id: Mapped[UUID | None]
    # The accounts the provider listed for this sign-in: [{account_ref, display_name, detail}].
    accounts: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(String(300))
