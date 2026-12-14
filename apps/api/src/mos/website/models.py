"""Sites, their protected zones (backlog 6.1.1) and changes to their pages (6.1.2)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

# cms: changed through a connected CMS account. assisted: no access; a person makes changes.
MODES = ("cms", "assisted")
STATUSES = ("active", "archived")
ZONE_KINDS = ("path", "resource")
# A site change: an update of a page the CMS has, or a new page.
CHANGE_KINDS = ("update", "new")
# draft: written, not yet sent for review. in_review: its checks ran; a person decides.
# approved: may be published (6.1.4). rejected, superseded: final.
CHANGE_STATUSES = ("draft", "in_review", "approved", "rejected", "superseded")
CHANGE_OPEN = ("draft", "in_review", "approved")
MAX_CHANGE_CLAIMS = 20


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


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


class SiteChange(IdMixin, TimestampMixin, Base):
    """A versioned draft of one page of a site (backlog 6.1.2): an update of a page the CMS
    has, with the page as it was when drafted (its fields, the CMS's version marker and a
    hash), or a new page at the address the CMS will give it. Its text never changes once
    written (a trigger keeps it so): a newer draft for the same page supersedes it. Its
    checks (6.1.3) are kept with it; a person other than its writer approves it."""

    __tablename__ = "site_change"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
        ),
        # Checked at commit: the older change is marked before the newer one is inserted.
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "superseded_by_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint(_in("kind", CHANGE_KINDS), name="kind_valid"),
        CheckConstraint(_in("status", CHANGE_STATUSES), name="status_valid"),
        CheckConstraint("data_realm IN ('live', 'demo', 'test')", name="realm_valid"),
        CheckConstraint("jsonb_typeof(fields) = 'object'", name="fields_object"),
        CheckConstraint(
            "(kind = 'update') = (page_ref IS NOT NULL AND before IS NOT NULL"
            " AND before_version IS NOT NULL AND before_hash IS NOT NULL)"
            " AND (kind = 'new') = (slug IS NOT NULL)",
            name="kind_has_its_page",
        ),
        CheckConstraint(
            "status NOT IN ('in_review', 'approved', 'rejected') OR qa IS NOT NULL",
            name="reviewed_has_checks",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'rejected')"
            " OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_has_person",
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by <> created_by", name="creator_not_reviewer"
        ),
        CheckConstraint(
            "(status = 'superseded') = (superseded_by_id IS NOT NULL)",
            name="superseded_names_newer",
        ),
        # One open change per page of a site.
        Index(
            "uq_site_change_open",
            "site_id",
            "path",
            unique=True,
            postgresql_where=text(_in("status", CHANGE_OPEN)),
        ),
        CheckConstraint(f"cardinality(claim_ids) <= {MAX_CHANGE_CLAIMS}", name="claims_limited"),
        Index("ix_site_change_site", "site_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    site_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(10))
    # The CMS's kind of page ("page", "post"), its id (an update), its address (normalized;
    # for a new page, the one the CMS gives) and, for a new page, the slug asked for.
    page_kind: Mapped[str] = mapped_column(String(40))
    page_ref: Mapped[str | None] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(String(2000))
    slug: Mapped[str | None] = mapped_column(String(100))
    # The page's text after the change: title, body (HTML), excerpt, meta_title,
    # meta_description, canonical.
    fields: Mapped[dict[str, str]] = mapped_column(JSONB)
    # Approved claims that back the figures in it (creative claims).
    claim_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), default=list)
    # An update: the page as the CMS returned it when drafted ({fields, version, url,
    # read_at}), its version marker, and the sha256 of its fields.
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    before_version: Mapped[str | None] = mapped_column(String(200))
    before_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12))
    # The newest run of its checks (mos.website.checks): {stage, outcome, checks, registry,
    # at}.
    qa: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(1000))
    superseded_by_id: Mapped[UUID | None]
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
