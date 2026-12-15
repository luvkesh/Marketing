"""reservations a budget change replaces

``budget_reservation`` (backlog 7.4.3) gains what lets a change to a running campaign's
budget take the place of the campaign's earlier reservations from a day on, so the ledger
never counts both: ``seq`` (which came first), ``exposure`` (the spend each was held for,
so its days before that day still count), ``replaces_from`` and ``applied_at`` (when the
platform said the action ran). Reservations made before keep no exposure and count in
full. Expand only.

Revision ID: 0089
Revises: 0088
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "budget_reservation",
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
    )
    op.add_column(
        "budget_reservation",
        sa.Column("exposure", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("budget_reservation", sa.Column("replaces_from", sa.Date(), nullable=True))
    op.add_column(
        "budget_reservation",
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_budget_reservation_replaces_named"),
        "budget_reservation",
        "replaces_from IS NULL OR (exposure IS NOT NULL AND campaign_ref IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_budget_reservation_applied_committed"),
        "budget_reservation",
        "applied_at IS NULL OR committed_at IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_budget_reservation_applied_committed"), "budget_reservation", type_="check"
    )
    op.drop_constraint(
        op.f("ck_budget_reservation_replaces_named"), "budget_reservation", type_="check"
    )
    op.drop_column("budget_reservation", "applied_at")
    op.drop_column("budget_reservation", "replaces_from")
    op.drop_column("budget_reservation", "exposure")
    op.drop_column("budget_reservation", "seq")
