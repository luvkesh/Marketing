"""what a scan of the brand's own website found

``brand_scan`` (backlog 1.4.7): one row per finished read of the brand's site, with what
code read from its pages (name, tagline, colours, fonts, logos, images, products, social
profiles) and what changed since the brand's previous scan. Only what a person kept from
it (``applied``, ``applied_by``, ``applied_at``) changes afterwards; a trigger keeps the rest.

Revision ID: 0212
Revises: 0211
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0212"
down_revision = "0211"
branch_labels = None
depends_on = None

KEPT = "ARRAY['applied', 'applied_by', 'applied_at']"
APPLIED_ONLY = f"""
CREATE FUNCTION mos_brand_scan_applied_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF to_jsonb(NEW) - {KEPT} IS DISTINCT FROM to_jsonb(OLD) - {KEPT} THEN
        RAISE EXCEPTION 'a brand scan keeps what it found; only what was kept changes'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "brand_scan",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_read_id", sa.Uuid(), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("pages_scanned", sa.Integer(), nullable=False),
        sa.Column("found", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("previous_scan_id", sa.Uuid(), nullable=True),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("applied", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("applied_by", sa.Uuid(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('scanned', 'failed')", name=op.f("ck_brand_scan_status_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_brand_scan_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_brand_scan_failure_has_reason"),
        ),
        sa.CheckConstraint("pages_scanned >= 0", name=op.f("ck_brand_scan_pages_counted")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_brand_scan_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
            name=op.f("fk_brand_scan_organization_id_brand_id_site_read_id_research_site_read"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brand_scan")),
        sa.UniqueConstraint("site_read_id", name=op.f("uq_brand_scan_site_read_id")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_brand_scan_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_brand_scan_brand", "brand_scan", ["brand_id", "created_at"], unique=False)
    op.create_index(
        op.f("ix_brand_scan_organization_id"), "brand_scan", ["organization_id"], unique=False
    )
    enable_tenant_rls("brand_scan")
    grant_purge("brand_scan")
    grant_dml("brand_scan", delete=False)
    op.execute(APPLIED_ONLY)
    op.execute(
        "CREATE TRIGGER brand_scan_applied_only BEFORE UPDATE ON brand_scan "
        "FOR EACH ROW EXECUTE FUNCTION mos_brand_scan_applied_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER brand_scan_applied_only ON brand_scan")
    op.execute("DROP FUNCTION mos_brand_scan_applied_only()")
    op.drop_index(op.f("ix_brand_scan_organization_id"), table_name="brand_scan")
    op.drop_index("ix_brand_scan_brand", table_name="brand_scan")
    op.drop_table("brand_scan")
