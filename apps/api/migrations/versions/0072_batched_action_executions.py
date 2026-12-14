"""batched action executions

A batched action type (email.send, whatsapp.broadcast) is decided once and executed in
batches: ``action_execution`` gains ``batch`` (0, or the batch number from 1), and an
execution is single-use per request and batch instead of per request.

Downgrading refuses while any batch execution exists: the old unique constraint would not
hold, and dropping those rows would lose the record of what was sent.

Revision ID: 0072
Revises: 0071
"""

import sqlalchemy as sa
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "action_execution",
        sa.Column("batch", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_action_execution_batch_valid"), "action_execution", "batch >= 0"
    )
    op.drop_constraint(
        op.f("uq_action_execution_action_request_id"), "action_execution", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_action_execution_action_request_id_batch"),
        "action_execution",
        ["action_request_id", "batch"],
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM action_execution WHERE batch > 0) THEN
                RAISE EXCEPTION 'batch executions exist; they would be lost';
            END IF;
        END
        $$
        """
    )
    op.drop_constraint(
        op.f("uq_action_execution_action_request_id_batch"), "action_execution", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_action_execution_action_request_id"), "action_execution", ["action_request_id"]
    )
    op.drop_constraint(op.f("ck_action_execution_batch_valid"), "action_execution", type_="check")
    op.drop_column("action_execution", "batch")
