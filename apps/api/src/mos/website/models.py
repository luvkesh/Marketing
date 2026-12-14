"""Sites and their protected zones (backlog 6.1.1)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# cms: changed through a connected CMS account. assisted: no access; a person makes changes.
MODES = ("cms", "assisted")
STATUSES = ("active", "archived")
ZONE_KINDS = ("path", "resource")


class Site(IdMixin, TimestampMixin, Base):
    """A brand's website. With a CMS account its address is the one the CMS reports, so the
    domain is verified; without one (assisted) a person gives it and it is not."""

    __tablename__ = "site"
    __table_args__ = (
        brand_fk(),
        # The target of brand-scoped references (zones; site changes later).
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
        ),
        CheckConstraint("mode IN ('cms', 'assisted')", name="mode_valid"),
        CheckConstraint("status IN ('active', 'archived')", name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("base_url LIKE 'https://%'", name="https_only"),
        CheckConstraint(
            "(mode = 'cms') = (integration_account_id IS NOT NULL AND platform IS NOT NULL"
            " AND domain_verified_at IS NOT NULL)",
            name="cms_has_account",
        ),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="archived_has_time"
        ),
        # One active site per domain per brand, and a CMS account backs one active site.
        Index(
            "uq_site_domain_active",
            "brand_id",
            "domain",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_site_account_active",
            "integration_account_id",
            unique=True,
            postgresql_where=text("status = 'active' AND integration_account_id IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(300))
    domain: Mapped[str] = mapped_column(String(253))
    mode: Mapped[str] = mapped_column(String(10))
    integration_account_id: Mapped[UUID | None]
    platform: Mapped[str | None] = mapped_column(String(60))
    domain_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="active")
    data_realm: Mapped[str] = mapped_column(String(10))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class SiteZone(IdMixin, TimestampMixin, Base):
    """A protected zone a brand added to its site: pages (a path pattern) or a kind of
    resource the product must never change. The default zones are code
    (``mos.website.zones.DEFAULTS``) and are not stored, so they cannot be removed."""

    __tablename__ = "site_zone"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("kind IN ('path', 'resource')", name="kind_valid"),
        CheckConstraint("(removed_at IS NULL) = (removed_by IS NULL)", name="removed_has_person"),
        Index(
            "uq_site_zone_active",
            "site_id",
            "kind",
            "pattern",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    pattern: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
