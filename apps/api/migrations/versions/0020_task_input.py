"""task input

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task", sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("task", sa.Column("input_contract", sa.String(length=80), nullable=True))
    op.create_check_constraint(
        op.f("ck_task_input_with_contract"), "task", "(input IS NULL) = (input_contract IS NULL)"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_task_input_with_contract"), "task", type_="check")
    op.drop_column("task", "input_contract")
    op.drop_column("task", "input")
