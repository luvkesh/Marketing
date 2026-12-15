"""hard budgets that stop their campaigns

``budget_stop`` (backlog 7.5.2): a hard budget the ad platforms' reported spend reached in
one of its windows, once per window and budget version; it pauses the campaigns under it.
Each pause is an ``ads.pause`` asked by the budget itself, so
``action_request.requester_type`` now also takes ``budget`` (its ref is the budget's id).
Expand only.

Revision ID: 0091
Revises: 0090
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_action_request_requester_valid"), "action_request", type_="check")
    op.create_check_constraint(
        op.f("ck_action_request_requester_valid"),
        "action_request",
        "requester_type IN ('user', 'agent', 'pause', 'budget')",
    )
    op.create_table(
        "budget_stop",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("budget_version", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("limit_minor", sa.BigInteger(), nullable=False),
        sa.Column("spent_minor", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), nullable=True),
        sa.Column("reached_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paused", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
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
            "kind IN ('estimated', 'confirmed')", name=op.f("ck_budget_stop_kind_valid")
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_budget_stop_currency_format")),
        sa.CheckConstraint("window_end > window_start", name=op.f("ck_budget_stop_window_valid")),
        sa.CheckConstraint(
            "spent_minor > 0 AND spent_minor >= limit_minor", name=op.f("ck_budget_stop_reached")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_budget_stop_realm_valid")
        ),
        sa.CheckConstraint(
            "paused >= 0 AND failed >= 0", name=op.f("ck_budget_stop_counts_positive")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "budget_id"],
            ["budget.organization_id", "budget.id"],
            name=op.f("fk_budget_stop_organization_id_budget_id_budget"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_stop")),
        sa.UniqueConstraint(
            "budget_id",
            "window_start",
            "budget_version",
            name=op.f("uq_budget_stop_budget_id_window_start_budget_version"),
        ),
    )
    op.create_index(op.f("ix_budget_stop_organization_id"), "budget_stop", ["organization_id"])
    op.create_index(
        "ix_budget_stop_budget", "budget_stop", ["organization_id", "budget_id", "window_start"]
    )
    enable_tenant_rls("budget_stop")
    grant_purge("budget_stop")
    grant_dml("budget_stop", delete=False)


def downgrade() -> None:
    op.drop_table("budget_stop")
    op.drop_constraint(op.f("ck_action_request_requester_valid"), "action_request", type_="check")
    op.create_check_constraint(
        op.f("ck_action_request_requester_valid"),
        "action_request",
        "requester_type IN ('user', 'agent', 'pause')",
    )
