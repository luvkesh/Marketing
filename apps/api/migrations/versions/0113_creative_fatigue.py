"""creative fatigue

``creative_fatigue`` (backlog 8.3.2): a post whose click-through or engagement rate fell
while its frequency rose, judged after a sync by measurement's ``fatigue@1`` over its daily
lifetime snapshots, with the rate (fitted) and frequency at the start and end, slopes,
p-values and the series judged. One per post, rate KPI and method; a person acknowledges
or dismisses it.
Expand only.

Revision ID: 0113
Revises: 0112
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None


def _number(name: str, scale: int = 6, precision: int = 30) -> sa.Column[object]:
    return sa.Column(name, sa.Numeric(precision=precision, scale=scale), nullable=False)


def upgrade() -> None:
    op.create_table(
        "creative_fatigue",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=True),
        sa.Column("entity_type", sa.String(length=40), nullable=False),
        sa.Column("entity_id", sa.String(length=200), nullable=False),
        sa.Column("kpi_key", sa.String(length=64), nullable=False),
        sa.Column("kpi_version", sa.Integer(), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("days_used", sa.Integer(), nullable=False),
        _number("rate_start"),
        _number("rate_end"),
        _number("rate_slope"),
        _number("rate_p_value", precision=10),
        _number("frequency_start"),
        _number("frequency_end"),
        _number("frequency_slope"),
        _number("frequency_p_value", precision=10),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("series", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=15), nullable=False),
        sa.Column("acted_by", sa.Uuid(), nullable=True),
        sa.Column("acted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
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
            "status IN ('new', 'acknowledged', 'dismissed')",
            name=op.f("ck_creative_fatigue_status_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_creative_fatigue_realm_valid"),
        ),
        sa.CheckConstraint("first_day < last_day", name=op.f("ck_creative_fatigue_day_order")),
        sa.CheckConstraint("days_used >= 7", name=op.f("ck_creative_fatigue_enough_days")),
        sa.CheckConstraint(
            "(status = 'new') = (acted_by IS NULL) AND (acted_by IS NULL) = (acted_at IS NULL)",
            name=op.f("ck_creative_fatigue_acted_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_creative_fatigue_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "data_source_id", "data_realm"],
            ["data_source.organization_id", "data_source.id", "data_source.data_realm"],
            name="fk_creative_fatigue_source_realm",
        ),
        sa.ForeignKeyConstraint(
            ["acted_by"], ["app_user.id"], name=op.f("fk_creative_fatigue_acted_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_creative_fatigue")),
        sa.UniqueConstraint(
            "organization_id",
            "data_source_id",
            "entity_type",
            "entity_id",
            "kpi_key",
            "kpi_version",
            "method",
            name="uq_creative_fatigue_entity_kpi",
        ),
    )
    op.create_index(
        op.f("ix_creative_fatigue_organization_id"), "creative_fatigue", ["organization_id"]
    )
    op.create_index(
        "ix_creative_fatigue_brand_day",
        "creative_fatigue",
        ["organization_id", "brand_id", "last_day"],
    )
    enable_tenant_rls("creative_fatigue")
    grant_purge("creative_fatigue")
    # Acknowledging or dismissing updates the row; rows are never deleted.
    grant_dml("creative_fatigue", delete=False)


def downgrade() -> None:
    op.drop_table("creative_fatigue")
