"""budgets

``budget`` and ``budget_revision`` (backlog 7.1.1): the organization's spending limits, by
brand, channel and planning campaign or not, for each calendar period or in total, in one
currency; set by people only. Budgets are retired, never deleted; revisions are
append-only. Expand only.

Revision ID: 0082
Revises: 0081
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

PERIODS = "('day', 'week', 'month', 'quarter', 'year', 'total')"
LIMIT = "limit_minor > 0 AND limit_minor <= 1000000000000000"


def upgrade() -> None:
    op.create_table(
        "budget",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.String(length=40), nullable=True),
        sa.Column("campaign_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("period", sa.String(length=10), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("time_zone", sa.String(length=64), nullable=False),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("hard", sa.Boolean(), nullable=False),
        sa.Column("protected", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_by", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint(f"period IN {PERIODS}", name=op.f("ck_budget_period_valid")),
        sa.CheckConstraint("status IN ('active', 'retired')", name=op.f("ck_budget_status_valid")),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_budget_currency_format")),
        sa.CheckConstraint(LIMIT, name=op.f("ck_budget_limit_range")),
        sa.CheckConstraint(
            "channel IS NULL OR channel ~ '^[a-z0-9_]+$'", name=op.f("ck_budget_channel_format")
        ),
        sa.CheckConstraint(
            "campaign_id IS NULL OR brand_id IS NOT NULL", name=op.f("ck_budget_campaign_in_brand")
        ),
        sa.CheckConstraint(
            "period <> 'total' OR ends_on IS NOT NULL", name=op.f("ck_budget_total_has_end")
        ),
        sa.CheckConstraint(
            "ends_on IS NULL OR ends_on >= starts_on", name=op.f("ck_budget_dates_ordered")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_budget_version_positive")),
        sa.CheckConstraint(
            "(status = 'retired') = (retired_at IS NOT NULL)"
            " AND (retired_at IS NULL) = (retired_by IS NULL)",
            name=op.f("ck_budget_retired_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_budget_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name=op.f("fk_budget_organization_id_brand_id_campaign_id_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_budget_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["retired_by"], ["app_user.id"], name=op.f("fk_budget_retired_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget")),
        sa.UniqueConstraint("organization_id", "id", name=op.f("uq_budget_organization_id_id")),
    )
    op.create_index(op.f("ix_budget_organization_id"), "budget", ["organization_id"])
    op.create_index(
        "ix_budget_active",
        "budget",
        ["organization_id", "brand_id"],
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "budget_revision",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("hard", sa.Boolean(), nullable=False),
        sa.Column("protected", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("loosened", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_budget_revision_version_positive")),
        sa.CheckConstraint(
            "status IN ('active', 'retired')", name=op.f("ck_budget_revision_status_valid")
        ),
        sa.CheckConstraint(LIMIT, name=op.f("ck_budget_revision_limit_range")),
        sa.ForeignKeyConstraint(
            ["organization_id", "budget_id"],
            ["budget.organization_id", "budget.id"],
            name=op.f("fk_budget_revision_organization_id_budget_id_budget"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"], ["app_user.id"], name=op.f("fk_budget_revision_changed_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_revision")),
        sa.UniqueConstraint(
            "budget_id", "version", name=op.f("uq_budget_revision_budget_id_version")
        ),
    )
    op.create_index(
        op.f("ix_budget_revision_organization_id"), "budget_revision", ["organization_id"]
    )
    for table in ("budget", "budget_revision"):
        enable_tenant_rls(table)
        grant_purge(table)
    grant_dml("budget", delete=False)
    grant_dml("budget_revision", append_only=True)


def downgrade() -> None:
    op.drop_table("budget_revision")
    op.drop_table("budget")
