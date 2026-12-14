"""asset licences

``asset_license`` records the terms each asset is used under (backlog 4.3.1): its basis
(owned, licensed, generated, public domain), who licenses it, the terms, scope and dates.
Licences are append-only; the newest is the asset's current licence.

Revision ID: 0053
Revises: 0052
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_license",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("basis", sa.String(length=15), nullable=False),
        sa.Column("licensor", sa.String(length=200), nullable=True),
        sa.Column("terms", sa.String(length=4000), nullable=True),
        sa.Column("scope", sa.String(length=1000), nullable=True),
        sa.Column("source_url", sa.String(length=2000), nullable=True),
        sa.Column("reference", sa.String(length=200), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "basis <> 'licensed' OR terms IS NOT NULL",
            name=op.f("ck_asset_license_licensed_has_terms"),
        ),
        sa.CheckConstraint(
            "basis IN ('owned', 'licensed', 'generated', 'public_domain')",
            name=op.f("ck_asset_license_basis_valid"),
        ),
        sa.CheckConstraint(
            "basis NOT IN ('licensed', 'generated') OR licensor IS NOT NULL",
            name=op.f("ck_asset_license_licensed_names_licensor"),
        ),
        sa.CheckConstraint(
            "created_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_asset_license_actor_valid"),
        ),
        sa.CheckConstraint(
            "expires_on IS NULL OR starts_on IS NULL OR expires_on >= starts_on",
            name=op.f("ck_asset_license_dates_ordered"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name=op.f("fk_asset_license_organization_id_brand_id_asset_id_creative_asset"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_license")),
    )
    op.create_index(
        "ix_asset_license_asset", "asset_license", ["asset_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_asset_license_organization_id"), "asset_license", ["organization_id"], unique=False
    )
    enable_tenant_rls("asset_license")
    grant_purge("asset_license")
    # A licence is never changed: a new one replaces it and the history stays.
    grant_dml("asset_license", append_only=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_asset_license_organization_id"), table_name="asset_license")
    op.drop_index("ix_asset_license_asset", table_name="asset_license")
    op.drop_table("asset_license")
