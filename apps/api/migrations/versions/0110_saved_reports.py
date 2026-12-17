"""saved reports

Saved report definitions (backlog 9.3.1): registry KPIs pinned to a version, channels,
a granularity, a fixed or rolling range and the data realm. A definition stores no
numbers; running it asks measurement. Expand only: a new table, dropped on downgrade.

Revision ID: 0110
Revises: 0107
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0110"
down_revision = "0107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_report",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kpis", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("channels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("granularity", sa.String(length=10), nullable=False),
        sa.Column("range_kind", sa.String(length=10), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("rolling_days", sa.Integer(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "granularity IN ('total', 'day', 'week', 'month')",
            name=op.f("ck_saved_report_granularity_valid"),
        ),
        sa.CheckConstraint(
            "range_kind IN ('fixed', 'rolling')", name=op.f("ck_saved_report_range_kind_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_saved_report_data_realm_valid"),
        ),
        sa.CheckConstraint(
            "(range_kind = 'fixed' AND period_start IS NOT NULL AND period_end IS NOT NULL"
            " AND period_end >= period_start AND rolling_days IS NULL)"
            " OR (range_kind = 'rolling' AND rolling_days BETWEEN 1 AND 366"
            " AND period_start IS NULL AND period_end IS NULL)",
            name=op.f("ck_saved_report_range_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(kpis) = 'array' AND jsonb_array_length(kpis) >= 1",
            name=op.f("ck_saved_report_kpis_list"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(channels) = 'array'", name=op.f("ck_saved_report_channels_list")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(context) = 'object'", name=op.f("ck_saved_report_context_object")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_saved_report_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_report")),
    )
    op.create_index(op.f("ix_saved_report_organization_id"), "saved_report", ["organization_id"])
    op.create_index(
        "ix_saved_report_org_created", "saved_report", ["organization_id", "created_at"]
    )
    enable_tenant_rls("saved_report")
    grant_purge("saved_report")
    grant_dml("saved_report")


def downgrade() -> None:
    op.drop_table("saved_report")
