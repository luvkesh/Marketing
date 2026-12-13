"""``integration_credential``: one integration account's platform sign-in, sealed.

Only the sealed form is stored: the wrapped data key, the nonce and the ciphertext. What
the product shows without opening it (scopes, expiry, when it was stored) is kept beside
it. A row is replaced when the account signs in again or its token is refreshed (version
goes up), and deleted when the account is revoked.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin

CREDENTIAL_KINDS = ("oauth2",)


class IntegrationCredential(IdMixin, TimestampMixin, Base):
    __tablename__ = "integration_credential"
    __table_args__ = (
        # Same organization guaranteed by the database (plain FKs skip row-level security).
        ForeignKeyConstraint(
            ["organization_id", "integration_account_id"],
            ["integration_account.organization_id", "integration_account.id"],
            ondelete="CASCADE",
            name="fk_integration_credential_account",
        ),
        UniqueConstraint("integration_account_id"),
        CheckConstraint("kind IN ('oauth2')", name="kind_valid"),
        CheckConstraint("key_provider IN ('aws_kms', 'local')", name="key_provider_valid"),
        CheckConstraint("octet_length(nonce) = 12", name="nonce_length"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    integration_account_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(20))
    key_provider: Mapped[str] = mapped_column(String(20))
    # The KMS key (ARN) that wrapped the data key, or the local key ring's id.
    key_id: Mapped[str] = mapped_column(String(300))
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(300)))
    # When the access token stops working (None: the platform did not say).
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    has_refresh_token: Mapped[bool]
    version: Mapped[int] = mapped_column(Integer)
    # The person who signed in; None when the connector worker refreshed the token.
    stored_by: Mapped[UUID | None]
