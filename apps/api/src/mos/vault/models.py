"""``integration_credential``: one platform sign-in (an OAuth grant), sealed.

A sign-in belongs to a brand and may cover several platform accounts (one Google sign-in
can read several Analytics properties), so integration accounts point at it
(``integration_account.credential_id``) rather than the other way round. Only the sealed
form is stored: the wrapped data key, the nonce and the ciphertext. What the product shows
without opening it (scopes, expiry, when it was stored) is kept beside it. A row is
replaced when the token is refreshed (version goes up) and deleted once no account uses it.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

CREDENTIAL_KINDS = ("oauth2",)


class IntegrationCredential(IdMixin, TimestampMixin, Base):
    __tablename__ = "integration_credential"
    __table_args__ = (
        brand_fk(),
        # Target of integration_account's composite foreign key (same organization).
        UniqueConstraint("organization_id", "id"),
        # Whose grant a sign-in is (migration 0035).
        Index(
            "ix_integration_credential_subject",
            "provider",
            "subject_hash",
            postgresql_where=text("subject_hash IS NOT NULL"),
        ),
        CheckConstraint("kind IN ('oauth2', 'api_token')", name="kind_valid"),
        CheckConstraint("key_provider IN ('aws_kms', 'local')", name="key_provider_valid"),
        CheckConstraint("octet_length(nonce) = 12", name="nonce_length"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    # Who issued it (e.g. "google", "meta"): one sign-in serves that provider's connectors.
    provider: Mapped[str] = mapped_column(String(40))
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
    # Whose grant this is at the provider: HMAC-SHA256 of the provider's user id under the
    # deployment's ``sign_in_subject_key``. None when unknown (then it is never revoked at
    # the provider, which would also cut off that person's other sign-ins).
    subject_hash: Mapped[str | None] = mapped_column(String(64))


SECRET_PURPOSES = ("ingestion_key", "customer_ref_key")
SECRET_STATUSES = ("active", "retired")


class VaultSecret(IdMixin, TimestampMixin, Base):
    """A key we made ourselves and keep sealed (ADR-023), unlike a platform sign-in:

    - ``ingestion_key``: a brand's key for signing orders and conversions it sends us
      (backlog 7.6.1). Shown once when issued; the API opens it to check each signature.
      Rotating retires it with a grace period (``usable_until``) so the sender can switch.
    - ``customer_ref_key``: the organization's key for the keyed hash of a customer's
      email address, phone number or id on an order (``brand_id`` NULL). Never shown and
      never rotated: a new key would make every earlier customer reference unmatchable.

    Sealed like ``integration_credential``: a data key per row from KMS (or the local key
    ring), the encryption context naming the purpose, organization and secret."""

    __tablename__ = "vault_secret"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        Index(
            "uq_vault_secret_active_brand",
            "organization_id",
            "purpose",
            "brand_id",
            unique=True,
            postgresql_where=text("status = 'active' AND brand_id IS NOT NULL"),
        ),
        Index(
            "uq_vault_secret_active_org",
            "organization_id",
            "purpose",
            unique=True,
            postgresql_where=text("status = 'active' AND brand_id IS NULL"),
        ),
        CheckConstraint(
            "purpose IN ('ingestion_key', 'customer_ref_key', 'payment_webhook_key')",
            name="purpose_valid",
        ),
        CheckConstraint("status IN ('active', 'retired')", name="status_valid"),
        CheckConstraint(
            "(purpose IN ('ingestion_key', 'payment_webhook_key')) = (brand_id IS NOT NULL)",
            name="brand_fits_purpose",
        ),
        CheckConstraint("key_provider IN ('aws_kms', 'local')", name="key_provider_valid"),
        CheckConstraint("octet_length(nonce) = 12", name="nonce_length"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("status = 'retired' OR usable_until IS NULL", name="active_has_no_end"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID | None]
    purpose: Mapped[str] = mapped_column(String(20))
    # 1 for the first key of its purpose and brand, one more for each key issued after it.
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10))
    # A retired key still opens until then (a rotation's grace period); NULL: never again.
    usable_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    key_provider: Mapped[str] = mapped_column(String(20))
    key_id: Mapped[str] = mapped_column(String(300))
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[UUID | None]
