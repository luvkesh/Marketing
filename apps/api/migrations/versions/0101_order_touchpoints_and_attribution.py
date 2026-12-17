"""order touchpoints and attribution

Backlog 7.6.2: ``order_touchpoint`` (where an order's customer came from, as the brand's
systems sent it), ``attribution_record`` (each touchpoint's share of its order per model;
money is split from the order's net value when read) and ``attribution_setting`` (the
share of orders with a touchpoint an even split needs). Touchpoints and records are
append-only for the app role. Expand only.

Revision ID: 0101
Revises: 0100
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attribution_setting",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("linear_min_coverage_percent", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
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
            "linear_min_coverage_percent BETWEEN 0 AND 100",
            name=op.f("ck_attribution_setting_coverage_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_attribution_setting_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attribution_setting")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            name=op.f("uq_attribution_setting_organization_id_brand_id"),
        ),
    )
    op.create_index(
        op.f("ix_attribution_setting_organization_id"),
        "attribution_setting",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "order_touchpoint",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("utm_source", sa.String(length=200), nullable=True),
        sa.Column("utm_medium", sa.String(length=200), nullable=True),
        sa.Column("utm_campaign", sa.String(length=200), nullable=True),
        sa.Column("utm_content", sa.String(length=200), nullable=True),
        sa.Column("utm_term", sa.String(length=200), nullable=True),
        sa.Column("click_id_kind", sa.String(length=10), nullable=True),
        sa.Column("click_id", sa.String(length=200), nullable=True),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("campaign_ref", sa.Uuid(), nullable=True),
        sa.Column("content_ref", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "click_id_kind IS NULL OR click_id_kind IN ('gclid', 'fbclid')",
            name=op.f("ck_order_touchpoint_click_kind"),
        ),
        sa.CheckConstraint(
            "(click_id_kind IS NULL) = (click_id IS NULL)",
            name=op.f("ck_order_touchpoint_click_id_given"),
        ),
        sa.CheckConstraint(
            "position BETWEEN 0 AND 19", name=op.f("ck_order_touchpoint_position_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_order_touchpoint_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            name=op.f("fk_order_touchpoint_organization_id_order_id_customer_order"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_touchpoint")),
        sa.UniqueConstraint(
            "order_id", "position", name=op.f("uq_order_touchpoint_order_id_position")
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_order_touchpoint_organization_id_id")
        ),
    )
    op.create_index(
        "ix_order_touchpoint_campaign",
        "order_touchpoint",
        ["organization_id", "campaign_ref"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_touchpoint_organization_id"),
        "order_touchpoint",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "attribution_record",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("touchpoint_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.String(length=20), nullable=False),
        sa.Column("share_num", sa.Integer(), nullable=False),
        sa.Column("share_den", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("lookback_days", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "model IN ('first_touch', 'last_touch', 'linear')",
            name=op.f("ck_attribution_record_model_valid"),
        ),
        sa.CheckConstraint(
            "lookback_days BETWEEN 1 AND 90", name=op.f("ck_attribution_record_lookback_range")
        ),
        sa.CheckConstraint(
            "share_num >= 1 AND share_den >= share_num",
            name=op.f("ck_attribution_record_share_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_attribution_record_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            name=op.f("fk_attribution_record_organization_id_order_id_customer_order"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "touchpoint_id"],
            ["order_touchpoint.organization_id", "order_touchpoint.id"],
            name=op.f("fk_attribution_record_organization_id_touchpoint_id_order_touchpoint"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attribution_record")),
        sa.UniqueConstraint(
            "order_id",
            "model",
            "touchpoint_id",
            name=op.f("uq_attribution_record_order_id_model_touchpoint_id"),
        ),
    )
    op.create_index(
        "ix_attribution_record_model",
        "attribution_record",
        ["organization_id", "brand_id", "model"],
        unique=False,
    )
    op.create_index(
        op.f("ix_attribution_record_organization_id"),
        "attribution_record",
        ["organization_id"],
        unique=False,
    )
    for table in ("attribution_setting", "order_touchpoint", "attribution_record"):
        enable_tenant_rls(table)
        grant_purge(table)
    grant_dml("order_touchpoint", append_only=True)
    grant_dml("attribution_record", append_only=True)
    grant_dml("attribution_setting", delete=False)


def downgrade() -> None:
    op.drop_table("attribution_record")
    op.drop_table("order_touchpoint")
    op.drop_table("attribution_setting")
