"""model usage attribution

What each model call is attributed to (backlog 2.7.1), written with the ledger row: rows
stay append-only, and earlier rows keep NULL (reported as unattributed).

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

COLUMNS = (
    sa.Column("department", sa.String(length=40), nullable=True),
    sa.Column("agent_ref", sa.String(length=80), nullable=True),
    sa.Column("task_id", sa.Uuid(), nullable=True),
    sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
    sa.Column("workflow_key", sa.String(length=80), nullable=True),
)


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column("model_usage", column)


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column("model_usage", column.name)
