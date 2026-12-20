"""listing updates

``listing_update``: a change a person asked to make to the brand's Google Business Profile
(an offer or an update post, opening hours, a photo), sent as ``content.listing_post``,
``content.listing_hours`` or ``content.listing_photo`` through the Action Gateway.

Revision ID: 0230
Revises: 0150
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0230"
down_revision = "0150"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listing_update",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("asset_version_id", sa.Uuid(), nullable=True),
        sa.Column("routine", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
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
            "(kind = 'photo') = (asset_version_id IS NOT NULL)",
            name=op.f("ck_listing_update_photo_names_it"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_listing_update_realm_valid")
        ),
        sa.CheckConstraint(
            "kind IN ('offer', 'update', 'hours', 'special_hours', 'photo')",
            name=op.f("ck_listing_update_kind_valid"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('offer', 'special_hours') OR starts_on IS NOT NULL",
            name=op.f("ck_listing_update_dated"),
        ),
        sa.CheckConstraint(
            "status <> 'live' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name=op.f("ck_listing_update_live_is_verified"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'awaiting_approval', 'live', 'unknown', 'failed')",
            name=op.f("ck_listing_update_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_listing_update_says_why"),
        ),
        sa.CheckConstraint(
            "attempts BETWEEN 0 AND 5", name=op.f("ck_listing_update_attempts_range")
        ),
        sa.CheckConstraint(
            "ends_on IS NULL OR ends_on >= starts_on",
            name=op.f("ck_listing_update_ends_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_listing_update_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name=op.f("fk_listing_update_organization_id_brand_id_asset_version_id_asset_version"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_listing_update_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_listing_update_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_listing_update_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_listing_update")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_listing_update_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name=op.f("uq_listing_update_organization_id_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_listing_update_brand", "listing_update", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_listing_update_organization_id"),
        "listing_update",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("listing_update")
    grant_purge("listing_update")
    grant_dml("listing_update", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_listing_update_organization_id"), table_name="listing_update")
    op.drop_index("ix_listing_update_brand", table_name="listing_update")
    op.drop_table("listing_update")
