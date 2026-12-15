"""spend checks

``spend_check`` (backlog 7.5.1): per ad account and day, what the platform reported its
campaigns spent against what the product's reservations allowed them, the campaigns
behind it, and the alert raised once when the day passed the organization's threshold
(``spend_alert_threshold``, per currency). Expand only.

Revision ID: 0090
Revises: 0089
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column[sa.DateTime]]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "spend_check",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reported_minor", sa.BigInteger(), nullable=False),
        sa.Column("allowed_minor", sa.BigInteger(), nullable=False),
        sa.Column("over_minor", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("campaigns", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("threshold", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.Uuid(), nullable=True),
        sa.Column("acknowledgement", sa.String(length=500), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "kind IN ('estimated', 'confirmed')", name=op.f("ck_spend_check_kind_valid")
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_spend_check_currency_format")),
        sa.CheckConstraint(
            "reported_minor >= 0 AND allowed_minor >= 0 AND over_minor >= 0"
            " AND over_minor <= reported_minor",
            name=op.f("ck_spend_check_amounts_range"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_spend_check_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(campaigns) = 'array'", name=op.f("ck_spend_check_campaigns_list")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(threshold) = 'object'", name=op.f("ck_spend_check_threshold_object")
        ),
        sa.CheckConstraint(
            "alerted_at IS NULL OR over_minor > 0", name=op.f("ck_spend_check_alert_over")
        ),
        sa.CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by IS NULL)"
            " AND (acknowledged_at IS NULL OR alerted_at IS NOT NULL)",
            name=op.f("ck_spend_check_acknowledged_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_spend_check_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_spend_check_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["acknowledged_by"],
            ["app_user.id"],
            name=op.f("fk_spend_check_acknowledged_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spend_check")),
        sa.UniqueConstraint(
            "integration_account_id", "day", name=op.f("uq_spend_check_integration_account_id_day")
        ),
    )
    op.create_index(op.f("ix_spend_check_organization_id"), "spend_check", ["organization_id"])
    op.create_index(
        "ix_spend_check_brand_day", "spend_check", ["organization_id", "brand_id", "day"]
    )
    op.create_index(
        "ix_spend_check_open_alerts",
        "spend_check",
        ["organization_id", "brand_id"],
        postgresql_where=sa.text("alerted_at IS NOT NULL AND acknowledged_at IS NULL"),
    )
    enable_tenant_rls("spend_check")
    grant_purge("spend_check")
    grant_dml("spend_check", delete=False)

    op.create_table(
        "spend_alert_threshold",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("percent", sa.SmallInteger(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'", name=op.f("ck_spend_alert_threshold_currency_format")
        ),
        sa.CheckConstraint(
            "amount_minor >= 0 AND amount_minor <= 1000000000000000",
            name=op.f("ck_spend_alert_threshold_amount_range"),
        ),
        sa.CheckConstraint(
            "percent >= 0 AND percent <= 1000",
            name=op.f("ck_spend_alert_threshold_percent_range"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["app_user.id"],
            name=op.f("fk_spend_alert_threshold_updated_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spend_alert_threshold")),
        sa.UniqueConstraint(
            "organization_id",
            "currency",
            name=op.f("uq_spend_alert_threshold_organization_id_currency"),
        ),
    )
    op.create_index(
        op.f("ix_spend_alert_threshold_organization_id"),
        "spend_alert_threshold",
        ["organization_id"],
    )
    enable_tenant_rls("spend_alert_threshold")
    grant_purge("spend_alert_threshold")
    grant_dml("spend_alert_threshold", delete=False)


def downgrade() -> None:
    op.drop_table("spend_alert_threshold")
    op.drop_table("spend_check")
