"""A strategy may cover a single day: period_end >= period_start (was >).

Revision ID: 0315
Revises: 0260
Create Date: 2026-12-20

Expand only: the new check accepts every row the old one did. Downgrade restores the strict
check, which fails while a one-day strategy exists (delete or widen it first).
"""

from alembic import op

revision = "0315"
down_revision = "0260"
branch_labels = None
depends_on = None

TABLE = "marketing_strategy"
NAME = "ck_marketing_strategy_period_order"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), TABLE, type_="check")
    op.create_check_constraint(op.f(NAME), TABLE, "period_end >= period_start")


def downgrade() -> None:
    op.drop_constraint(op.f(NAME), TABLE, type_="check")
    op.create_check_constraint(op.f(NAME), TABLE, "period_end > period_start")
