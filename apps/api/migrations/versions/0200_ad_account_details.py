"""ad account details given at setup

``ad_account_detail`` (backlog 1.4.6): the Meta and Google Ads accounts a company gives in
the guided setup, as identifiers only (no password or token), so the live connection made
later through each platform's sign-in knows which accounts are the brand's.

Revision ID: 0200
Revises: 0135
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0200"
down_revision = "0135"
branch_labels = None
depends_on = None

TABLE = "ad_account_detail"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("account_ref", sa.String(length=20), nullable=False),
        sa.Column("manager_ref", sa.String(length=20), nullable=True),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
            "platform IN ('meta_ads', 'google_ads')", name=op.f("ck_ad_account_detail_platform")
        ),
        sa.CheckConstraint(
            "account_ref ~ '^[0-9]+$'", name=op.f("ck_ad_account_detail_account_ref_digits")
        ),
        sa.CheckConstraint(
            "manager_ref IS NULL OR manager_ref ~ '^[0-9]+$'",
            name=op.f("ck_ad_account_detail_manager_ref_digits"),
        ),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'",
            name=op.f("ck_ad_account_detail_currency_iso"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_account_detail_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_account_detail")),
        sa.UniqueConstraint(
            "brand_id",
            "platform",
            "account_ref",
            name=op.f("uq_ad_account_detail_brand_id_platform_account_ref"),
        ),
    )
    op.create_index(op.f("ix_ad_account_detail_brand_id"), TABLE, ["brand_id"])
    op.create_index(op.f("ix_ad_account_detail_organization_id"), TABLE, ["organization_id"])
    enable_tenant_rls(TABLE)
    grant_dml(TABLE)
    grant_purge(TABLE)


def downgrade() -> None:
    op.drop_table(TABLE)
