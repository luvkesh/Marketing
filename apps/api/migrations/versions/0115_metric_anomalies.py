"""metric anomalies

``metric_anomaly`` (backlog 8.3.1): an unusual day of a brand's daily KPI series per
channel, found after a sync by measurement's ``robust_z@1`` check, with the expected range,
the score and the baseline it was computed from. One per series and day; a person
acknowledges or dismisses it. Expand only.

Revision ID: 0115
Revises: 0109, 0114 (joins the two heads main had after both were merged)
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0115"
down_revision = ("0109", "0114")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "metric_anomaly",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("kpi_key", sa.String(length=64), nullable=False),
        sa.Column("kpi_version", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=30, scale=6), nullable=False),
        sa.Column("unit", sa.String(length=15), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("classification", sa.String(length=15), nullable=False),
        sa.Column("expected_low", sa.Numeric(precision=30, scale=6), nullable=False),
        sa.Column("expected_high", sa.Numeric(precision=30, scale=6), nullable=False),
        sa.Column("score", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("direction", sa.String(length=4), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("baseline", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            name=op.f("ck_metric_anomaly_status_valid"),
        ),
        sa.CheckConstraint(
            "direction IN ('up', 'down')", name=op.f("ck_metric_anomaly_direction_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_metric_anomaly_realm_valid")
        ),
        sa.CheckConstraint(
            "classification IN ('measured', 'calculated', 'estimated', 'forecast', 'proxy', "
            "'unavailable')",
            name=op.f("ck_metric_anomaly_classification_valid"),
        ),
        sa.CheckConstraint(
            "expected_low <= expected_high", name=op.f("ck_metric_anomaly_expected_range_order")
        ),
        sa.CheckConstraint(
            "(status = 'new') = (acted_by IS NULL) AND (acted_by IS NULL) = (acted_at IS NULL)",
            name=op.f("ck_metric_anomaly_acted_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_metric_anomaly_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["acted_by"], ["app_user.id"], name=op.f("fk_metric_anomaly_acted_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_metric_anomaly")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "channel",
            "kpi_key",
            "kpi_version",
            "data_realm",
            "day",
            name="uq_metric_anomaly_series_day",
        ),
    )
    op.create_index(
        op.f("ix_metric_anomaly_organization_id"), "metric_anomaly", ["organization_id"]
    )
    op.create_index(
        "ix_metric_anomaly_brand_day", "metric_anomaly", ["organization_id", "brand_id", "day"]
    )
    enable_tenant_rls("metric_anomaly")
    grant_purge("metric_anomaly")
    # Acknowledging or dismissing updates the row; rows are never deleted.
    grant_dml("metric_anomaly", delete=False)


def downgrade() -> None:
    op.drop_table("metric_anomaly")
