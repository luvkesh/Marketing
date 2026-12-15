"""budget reservations

``budget_reservation`` (backlog 7.1.2): what one action request holds in one window of one
budget, the most it could spend there; held when the Action Gateway decides, committed
when it runs, released when it fails, is rejected or its approval expires. Never deleted.
Expand only.

Revision ID: 0083
Revises: 0082
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "budget_reservation",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("over_soft", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=20), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('held', 'committed', 'released')",
            name=op.f("ck_budget_reservation_status_valid"),
        ),
        sa.CheckConstraint(
            "amount_minor > 0 AND amount_minor <= 1000000000000000",
            name=op.f("ck_budget_reservation_amount_range"),
        ),
        sa.CheckConstraint(
            "window_end > window_start", name=op.f("ck_budget_reservation_window_ordered")
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'", name=op.f("ck_budget_reservation_currency_format")
        ),
        sa.CheckConstraint(
            "(status = 'committed') = (committed_at IS NOT NULL) OR status = 'released'",
            name=op.f("ck_budget_reservation_committed_complete"),
        ),
        sa.CheckConstraint(
            "(status = 'released') = (released_at IS NOT NULL)"
            " AND (released_at IS NULL) = (release_reason IS NULL)",
            name=op.f("ck_budget_reservation_released_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_budget_reservation_organization_id_action_request_id_action_request"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "budget_id"],
            ["budget.organization_id", "budget.id"],
            name=op.f("fk_budget_reservation_organization_id_budget_id_budget"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_reservation")),
        sa.UniqueConstraint(
            "action_request_id",
            "budget_id",
            "window_start",
            name=op.f("uq_budget_reservation_action_request_id_budget_id_window_start"),
        ),
    )
    op.create_index(
        op.f("ix_budget_reservation_organization_id"), "budget_reservation", ["organization_id"]
    )
    op.create_index(
        op.f("ix_budget_reservation_action_request_id"),
        "budget_reservation",
        ["action_request_id"],
    )
    op.create_index(
        "ix_budget_reservation_window", "budget_reservation", ["budget_id", "window_start"]
    )
    enable_tenant_rls("budget_reservation")
    grant_purge("budget_reservation")
    grant_dml("budget_reservation", delete=False)


def downgrade() -> None:
    op.drop_table("budget_reservation")
