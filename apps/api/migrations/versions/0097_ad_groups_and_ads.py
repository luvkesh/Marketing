"""ad groups and ads

``ad_group`` and ``advertisement`` (backlog 7.4.2 part 2): a launched campaign's ad groups
(Meta ad sets, Google ad groups) with the audience the platform reads back, and their ads
with the approved creative they show and the platform's ids of its uploaded images.
``ad_campaign.destination_url``: where its ads link to. Expand only.

Revision ID: 0097
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0097"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ad_group",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("ad_campaign_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=160), nullable=False),
        sa.Column("platform_ref", sa.String(length=300), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("audience", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ad_group_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(audience) = 'object'", name=op.f("ck_ad_group_audience_object")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'removed')", name=op.f("ck_ad_group_status_valid")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_ad_group_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
            name=op.f("fk_ad_group_organization_id_brand_id_ad_campaign_id_ad_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_group_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_group")),
        sa.UniqueConstraint(
            "ad_campaign_id", "platform_ref", name=op.f("uq_ad_group_ad_campaign_id_platform_ref")
        ),
        sa.UniqueConstraint("group_key", name=op.f("uq_ad_group_group_key")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_ad_group_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_ad_group_campaign",
        "ad_group",
        ["organization_id", "ad_campaign_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ad_group_organization_id"), "ad_group", ["organization_id"], unique=False
    )
    op.create_table(
        "advertisement",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("ad_campaign_id", sa.Uuid(), nullable=False),
        sa.Column("ad_group_id", sa.Uuid(), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=False),
        sa.Column("ad_key", sa.String(length=160), nullable=False),
        sa.Column("platform_ref", sa.String(length=300), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("creative_ref", sa.String(length=300), nullable=True),
        sa.Column("media", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("platform_status", sa.String(length=40), nullable=True),
        sa.Column("decision_id", sa.Uuid(), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_advertisement_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(media) = 'array' AND jsonb_array_length(media) >= 1",
            name=op.f("ck_advertisement_media_given"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'removed')", name=op.f("ck_advertisement_status_valid")
        ),
        sa.CheckConstraint(
            "replaced_by_id IS NULL OR replaced_by_id <> id",
            name=op.f("ck_advertisement_not_itself"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
            name=op.f("fk_advertisement_organization_id_brand_id_ad_campaign_id_ad_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_group_id"],
            ["ad_group.organization_id", "ad_group.brand_id", "ad_group.id"],
            name=op.f("fk_advertisement_organization_id_brand_id_ad_group_id_ad_group"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f("fk_advertisement_organization_id_brand_id_adaptation_id_channel_adaptation"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_advertisement_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_advertisement")),
        sa.UniqueConstraint(
            "ad_group_id", "platform_ref", name=op.f("uq_advertisement_ad_group_id_platform_ref")
        ),
        sa.UniqueConstraint("ad_key", name=op.f("uq_advertisement_ad_key")),
    )
    op.create_index(
        "ix_advertisement_group",
        "advertisement",
        ["organization_id", "ad_group_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_advertisement_organization_id"), "advertisement", ["organization_id"], unique=False
    )
    op.add_column(
        "ad_campaign", sa.Column("destination_url", sa.String(length=2000), nullable=True)
    )
    for table in ("ad_group", "advertisement"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_column("ad_campaign", "destination_url")
    op.drop_index(op.f("ix_advertisement_organization_id"), table_name="advertisement")
    op.drop_index("ix_advertisement_group", table_name="advertisement")
    op.drop_table("advertisement")
    op.drop_index(op.f("ix_ad_group_organization_id"), table_name="ad_group")
    op.drop_index("ix_ad_group_campaign", table_name="ad_group")
    op.drop_table("ad_group")
