"""site and site zone

``site`` (backlog 6.1.1): a brand's website, changed through a connected CMS account (its
address is the one the CMS reports, so the domain is verified) or, without one, by a person
(assisted). ``site_zone``: protected zones a brand added to a site, pages by path pattern or
kinds of resource the product must never change. The default zones are code and are not
stored. Sites are archived, zones removed by a person, never deleted by the app.

Revision ID: 0068
Revises: 0067
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("base_url", sa.String(length=300), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=True),
        sa.Column("platform", sa.String(length=60), nullable=True),
        sa.Column("domain_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(mode = 'cms') = (integration_account_id IS NOT NULL AND platform IS NOT NULL AND domain_verified_at IS NOT NULL)",
            name=op.f("ck_site_cms_has_account"),
        ),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name=op.f("ck_site_archived_has_time"),
        ),
        sa.CheckConstraint("base_url LIKE 'https://%'", name=op.f("ck_site_https_only")),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_site_realm_valid")
        ),
        sa.CheckConstraint("mode IN ('cms', 'assisted')", name=op.f("ck_site_mode_valid")),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f("ck_site_status_valid")),
        sa.ForeignKeyConstraint(
            ["archived_by"], ["app_user.id"], name=op.f("fk_site_archived_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_site_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_site_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site")),
        sa.UniqueConstraint(
            "organization_id", "brand_id", "id", name=op.f("uq_site_organization_id_brand_id_id")
        ),
    )
    op.create_index(op.f("ix_site_organization_id"), "site", ["organization_id"], unique=False)
    op.create_index(
        "uq_site_account_active",
        "site",
        ["integration_account_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND integration_account_id IS NOT NULL"),
    )
    op.create_index(
        "uq_site_domain_active",
        "site",
        ["brand_id", "domain"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "site_zone",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("pattern", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('path', 'resource')", name=op.f("ck_site_zone_kind_valid")),
        sa.CheckConstraint(
            "(removed_at IS NULL) = (removed_by IS NULL)",
            name=op.f("ck_site_zone_removed_has_person"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_site_zone_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_site_zone_organization_id_brand_id_site_id_site"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["removed_by"], ["app_user.id"], name=op.f("fk_site_zone_removed_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_zone")),
    )
    op.create_index(
        op.f("ix_site_zone_organization_id"), "site_zone", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_site_zone_active",
        "site_zone",
        ["site_id", "kind", "pattern"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    for table in ("site", "site_zone"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_site_zone_active",
        table_name="site_zone",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_index(op.f("ix_site_zone_organization_id"), table_name="site_zone")
    op.drop_table("site_zone")
    op.drop_index(
        "uq_site_domain_active", table_name="site", postgresql_where=sa.text("status = 'active'")
    )
    op.drop_index(
        "uq_site_account_active",
        table_name="site",
        postgresql_where=sa.text("status = 'active' AND integration_account_id IS NOT NULL"),
    )
    op.drop_index(op.f("ix_site_organization_id"), table_name="site")
    op.drop_table("site")
