from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin
from mos.iam.permissions import ROLES


class AppUser(IdMixin, TimestampMixin, Base):
    """A login identity. Global (not tenant-scoped); visible to tenants only via membership."""

    __tablename__ = "app_user"
    __table_args__ = (UniqueConstraint("oidc_issuer", "oidc_subject"),)

    oidc_issuer: Mapped[str] = mapped_column(String(300))
    oidc_subject: Mapped[str] = mapped_column(String(300))
    email: Mapped[str] = mapped_column(String(320), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")


class Membership(IdMixin, TimestampMixin, Base):
    __tablename__ = "membership"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id"),
        CheckConstraint(f"role IN {tuple(ROLES)}", name="role"),
        CheckConstraint("status IN ('invited', 'active', 'revoked')", name="status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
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
