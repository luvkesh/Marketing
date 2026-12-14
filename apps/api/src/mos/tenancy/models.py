from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin

ORG_STATUSES = ("active", "suspended", "deleted")
DATA_REALMS = ("live", "demo", "test")


class Organization(IdMixin, TimestampMixin, Base):
    __tablename__ = "organization"
    __table_args__ = (
        CheckConstraint(f"status IN {ORG_STATUSES}", name="status"),
        CheckConstraint(f"data_realm IN {DATA_REALMS}", name="data_realm"),
    )

    name: Mapped[str] = mapped_column(String(200))
    legal_name: Mapped[str | None] = mapped_column(String(300))
    default_currency: Mapped[str] = mapped_column(String(3), default="INR")
    region: Mapped[str] = mapped_column(String(40), default="ap-south-1")
    status: Mapped[str] = mapped_column(String(20), default="active")
    data_realm: Mapped[str] = mapped_column(String(10), default="live")


class Brand(IdMixin, TimestampMixin, Base):
    __tablename__ = "brand"
    __table_args__ = (
        # Lets child tables use a composite FK (organization_id, brand_id) so a row can
        # never point at another organization's brand (plain FKs bypass RLS).
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "name"),
        CheckConstraint("status IN ('active', 'archived')", name="status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organization.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    default_language: Mapped[str] = mapped_column(String(16), default="en-IN")
    status: Mapped[str] = mapped_column(String(20), default="active")


def brand_fk(column: str = "brand_id") -> ForeignKeyConstraint:
    """Composite FK for brand-scoped tables: same organization guaranteed by the database."""
    return ForeignKeyConstraint(
        ["organization_id", column],
        ["brand.organization_id", "brand.id"],
        ondelete="CASCADE",
    )
