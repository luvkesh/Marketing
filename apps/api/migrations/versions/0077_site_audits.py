"""site audits

``site_audit`` and ``site_audit_issue`` (backlog 6.3.3): a technical audit of a site from a
finished read of it, and the issues it found, open until a later read no longer finds
them. ``research_site_read.listed_storage_key``: the pages the site's sitemaps listed, kept
in object storage so an audit can check the site's links against them. Expand only.

Revision ID: 0077
Revises: 0076
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_audit",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("site_read_id", sa.Uuid(), nullable=False),
        sa.Column("read_finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pages_audited", sa.Integer(), nullable=False),
        sa.Column("pages_unread", sa.Integer(), nullable=False),
        sa.Column("sitemap_read", sa.Boolean(), nullable=False),
        sa.Column("found", sa.Integer(), nullable=False),
        sa.Column("opened", sa.Integer(), nullable=False),
        sa.Column("fixed", sa.Integer(), nullable=False),
        sa.Column("truncated", postgresql.ARRAY(sa.String(length=40)), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "pages_audited >= 0 AND pages_unread >= 0 AND found >= 0 AND opened >= 0 AND fixed >= 0",
            name=op.f("ck_site_audit_counts_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_site_audit_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
            name=op.f("fk_site_audit_organization_id_brand_id_site_read_id_research_site_read"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_audit_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_audit")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_site_audit_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint(
            "site_id", "site_read_id", name=op.f("uq_site_audit_site_id_site_read_id")
        ),
    )
    op.create_index(
        op.f("ix_site_audit_organization_id"), "site_audit", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_site_audit_site", "site_audit", ["site_id", "read_finished_at"], unique=False
    )
    op.create_table(
        "site_audit_issue",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("subject", sa.String(length=2000), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("first_audit_id", sa.Uuid(), nullable=False),
        sa.Column("last_audit_id", sa.Uuid(), nullable=False),
        sa.Column("fixed_audit_id", sa.Uuid(), nullable=True),
        sa.Column("fixed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'fixed') = (fixed_audit_id IS NOT NULL AND fixed_at IS NOT NULL)",
            name=op.f("ck_site_audit_issue_fixed_names_audit"),
        ),
        sa.CheckConstraint(
            "kind IN ('http_error', 'unreachable', 'redirect', 'noindex', 'missing_title', 'duplicate_title', 'missing_description', 'duplicate_description', 'missing_canonical', 'multiple_canonicals', 'canonical_off_site', 'canonical_broken', 'broken_link', 'no_sitemap', 'not_in_sitemap')",
            name=op.f("ck_site_audit_issue_kind_valid"),
        ),
        sa.CheckConstraint(
            "severity IN ('high', 'medium', 'low')", name=op.f("ck_site_audit_issue_severity_valid")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'fixed')", name=op.f("ck_site_audit_issue_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "first_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
            name=op.f("fk_site_audit_issue_organization_id_brand_id_first_audit_id_site_audit"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "fixed_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
            name=op.f("fk_site_audit_issue_organization_id_brand_id_fixed_audit_id_site_audit"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "last_audit_id"],
            ["site_audit.organization_id", "site_audit.brand_id", "site_audit.id"],
            name=op.f("fk_site_audit_issue_organization_id_brand_id_last_audit_id_site_audit"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_site_audit_issue_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_audit_issue_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_audit_issue")),
    )
    op.create_index(
        op.f("ix_site_audit_issue_organization_id"),
        "site_audit_issue",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_site_audit_issue_site", "site_audit_issue", ["site_id", "status"], unique=False
    )
    op.create_index(
        "uq_site_audit_issue_open",
        "site_audit_issue",
        ["site_id", "key"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.add_column(
        "research_site_read", sa.Column("listed_storage_key", sa.String(length=500), nullable=True)
    )
    for table in ("site_audit", "site_audit_issue"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_column("research_site_read", "listed_storage_key")
    op.drop_index(
        "uq_site_audit_issue_open",
        table_name="site_audit_issue",
        postgresql_where=sa.text("status = 'open'"),
    )
    op.drop_index("ix_site_audit_issue_site", table_name="site_audit_issue")
    op.drop_index(op.f("ix_site_audit_issue_organization_id"), table_name="site_audit_issue")
    op.drop_table("site_audit_issue")
    op.drop_index("ix_site_audit_site", table_name="site_audit")
    op.drop_index(op.f("ix_site_audit_organization_id"), table_name="site_audit")
    op.drop_table("site_audit")
