"""spend records

``spend_record`` (backlog 7.1.3): what one campaign of a brand's ad account spent on one
day, as the platform last reported it (estimated, then confirmed once the platform no
longer revises the day); one row per account, campaign and day. ``budget_reservation``
gains ``campaign_ref``, the ad campaign a reservation is for, so the ledger counts the
larger of a campaign's reservations and its spend. Expand only.

Revision ID: 0084
Revises: 0083
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "budget_reservation", sa.Column("campaign_ref", sa.String(length=300), nullable=True)
    )
    op.create_table(
        "spend_record",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("campaign_ref", sa.String(length=300), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), nullable=False),
        sa.Column("revisions", sa.Integer(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind IN ('estimated', 'confirmed')", name=op.f("ck_spend_record_kind_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_spend_record_realm_valid")
        ),
        sa.CheckConstraint(
            "amount_minor >= 0 AND amount_minor <= 1000000000000000",
            name=op.f("ck_spend_record_amount_range"),
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_spend_record_currency_format")),
        sa.CheckConstraint("revisions >= 0", name=op.f("ck_spend_record_revisions_positive")),
        sa.CheckConstraint(
            "(kind = 'confirmed') = (confirmed_at IS NOT NULL)",
            name=op.f("ck_spend_record_confirmed_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_spend_record_organization_id_brand_id_brand"),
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
                "fk_spend_record_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "sync_run_id"],
            ["sync_run.organization_id", "sync_run.id"],
            name=op.f("fk_spend_record_organization_id_sync_run_id_sync_run"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spend_record")),
        sa.UniqueConstraint(
            "integration_account_id",
            "campaign_ref",
            "day",
            name=op.f("uq_spend_record_integration_account_id_campaign_ref_day"),
        ),
    )
    op.create_index(op.f("ix_spend_record_organization_id"), "spend_record", ["organization_id"])
    op.create_index("ix_spend_record_day", "spend_record", ["organization_id", "currency", "day"])
    enable_tenant_rls("spend_record")
    grant_purge("spend_record")
    grant_dml("spend_record", delete=False)


def downgrade() -> None:
    op.drop_table("spend_record")
    op.drop_column("budget_reservation", "campaign_ref")
