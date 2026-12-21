from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin
from mos.iam.permissions import MEMBER_ROLES, OWNER_ONLY_PERMISSIONS, ROLES


class AppUser(IdMixin, TimestampMixin, Base):
    """A login identity. Global (not tenant-scoped); visible to tenants only via membership."""

    __tablename__ = "app_user"
    __table_args__ = (UniqueConstraint("oidc_issuer", "oidc_subject"),)

    oidc_issuer: Mapped[str] = mapped_column(String(300))
    oidc_subject: Mapped[str] = mapped_column(String(300))
    email: Mapped[str] = mapped_column(String(320), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")


_OWNER_ONLY = ", ".join(f"'{p}'" for p in sorted(OWNER_ONLY_PERMISSIONS))


class CustomRole(IdMixin, TimestampMixin, Base):
    """An organization's own named role (backlog 9.1.2): a subset of the built-in
    permissions, never an owner-only one. The row holds the current version; every change
    adds a ``custom_role_version`` row. Archived, never deleted (members' audit trail)."""

    __tablename__ = "custom_role"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        CheckConstraint("status IN ('active', 'archived')", name="status"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("cardinality(permissions) >= 1", name="permissions_given"),
        CheckConstraint(
            f"NOT (permissions && ARRAY[{_OWNER_ONLY}]::varchar[])", name="no_owner_only"
        ),
        Index(
            "uq_custom_role_active_name",
            "organization_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer, default=1)
    permissions: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    updated_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))


class CustomRoleVersion(IdMixin, Base):
    """One version of a custom role, as it was saved. Append-only."""

    __tablename__ = "custom_role_version"
    __table_args__ = (
        UniqueConstraint("role_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "role_id"],
            ["custom_role.organization_id", "custom_role.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("change IN ('created', 'updated', 'archived')", name="change"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    role_id: Mapped[UUID] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer)
    change: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(80))
    permissions: Mapped[list[str]] = mapped_column(ARRAY(String(60)))
    status: Mapped[str] = mapped_column(String(20))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Membership(IdMixin, TimestampMixin, Base):
    __tablename__ = "membership"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id"),
        CheckConstraint(f"role IN {tuple(MEMBER_ROLES)}", name="role"),
        CheckConstraint("(role = 'custom') = (custom_role_id IS NOT NULL)", name="custom_role"),
        ForeignKeyConstraint(
            ["organization_id", "custom_role_id"],
            ["custom_role.organization_id", "custom_role.id"],
        ),
        CheckConstraint("status IN ('invited', 'active', 'revoked')", name="status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    # Set exactly when ``role`` is ``custom``: the organization's role that gives the
    # member's permissions (its current version).
    custom_role_id: Mapped[UUID | None] = mapped_column(Uuid)
    # NULL = all brands; otherwise the brands this member may act on.
    brand_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    status: Mapped[str] = mapped_column(String(20), default="active")


class Invitation(IdMixin, TimestampMixin, Base):
    """An invitation to join an organization (backlog 1.2.5).

    Bound to one email address and a single-use secret (only its SHA-256 is kept): the
    person opens the link, signs in with that address and accepts, and becomes a member with
    the role and brands chosen here. Pending until accepted, revoked or replaced by a newer
    invitation for the same address; past ``expires_at`` it can no longer be accepted.
    """

    __tablename__ = "invitation"
    __table_args__ = (
        CheckConstraint(f"role IN {tuple(ROLES)}", name="role"),
        CheckConstraint("status IN ('pending', 'accepted', 'revoked')", name="status"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint(
            "(status = 'accepted') = (accepted_by IS NOT NULL AND accepted_at IS NOT NULL)",
            name="accepted_by_whom",
        ),
        CheckConstraint("(status = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_when"),
        # At most one open invitation per address in an organization.
        Index(
            "uq_invitation_pending_email",
            "organization_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(20))
    # NULL = all brands; otherwise the brands the new member may act on.
    brand_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    token_hash: Mapped[str] = mapped_column(String(64))
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecondStepPhone(IdMixin, TimestampMixin, Base):
    """A person's own number for sign-in codes, one per channel (migration 0355). Kept only
    once the person has typed back a code sent to it. Row-level security: own rows only."""

    __tablename__ = "user_second_step_phone"
    __table_args__ = (
        UniqueConstraint("user_id", "channel"),
        CheckConstraint("channel IN ('sms', 'whatsapp')", name="channel_valid"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(10))
    phone_e164: Mapped[str] = mapped_column(String(16))
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SecondStepChallenge(IdMixin, TimestampMixin, Base):
    """One sign-in code sent (or, for "app", one challenge at the provider)."""

    __tablename__ = "second_step_challenge"
    __table_args__ = (
        Index("ix_second_step_challenge_user_id_created_at", "user_id", "created_at"),
        CheckConstraint("purpose IN ('sign_in', 'enrol')", name="purpose_valid"),
        CheckConstraint("channel IN ('app', 'sms', 'whatsapp')", name="channel_valid"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    phone_e164: Mapped[str | None] = mapped_column(String(16))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    provider_challenge_id: Mapped[str | None] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
