"""brand scan pictures

Our own copies of the logos and photos a website scan found, so setup can show them
whatever the site allows other pages to show (``mos.research.scan_pictures``).
``brand_scan_picture`` keeps one row per picture of a scan: its object, or why it could not
be copied.

Revision ID: 0311
Revises: 0310
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0311"
down_revision = "0310"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brand_scan_picture",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("brand_scan_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("storage_key", sa.String(length=500), nullable=True),
        sa.Column("media_type", sa.String(length=20), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status <> 'refused' OR reason IS NOT NULL",
            name=op.f("ck_brand_scan_picture_refused_has_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'stored' OR (storage_key IS NOT NULL AND media_type IS NOT NULL)",
            name=op.f("ck_brand_scan_picture_stored_has_object"),
        ),
        sa.CheckConstraint(
            "status IN ('stored', 'refused')",
            name=op.f("ck_brand_scan_picture_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brand_scan_id"],
            ["brand_scan.organization_id", "brand_scan.brand_id", "brand_scan.id"],
            name=op.f("fk_brand_scan_picture_organization_id_brand_id_brand_scan_id_brand_scan"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_brand_scan_picture_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brand_scan_picture")),
        sa.UniqueConstraint(
            "brand_scan_id", "url", name=op.f("uq_brand_scan_picture_brand_scan_id_url")
        ),
    )
    op.create_index(
        op.f("ix_brand_scan_picture_organization_id"),
        "brand_scan_picture",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("brand_scan_picture")
    grant_purge("brand_scan_picture")
    # A copy is written once and never changed or deleted (the organization's purge removes it).
    grant_dml("brand_scan_picture", append_only=True)


def downgrade() -> None:
    # Setup shows the pictures from the website again. The copied files are left in storage
    # with no row naming them: delete the brand-scans/*/pictures/ objects by hand if needed.
    op.drop_index(op.f("ix_brand_scan_picture_organization_id"), table_name="brand_scan_picture")
    op.drop_table("brand_scan_picture")
