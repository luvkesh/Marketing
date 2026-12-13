"""source last synced

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "data_source", sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Sources synced before this column existed: their latest successful run.
    op.execute(
        "UPDATE data_source s SET last_synced_at = r.at FROM ("
        " SELECT data_source_id, max(coalesce(finished_at, started_at)) AS at"
        " FROM sync_run WHERE status = 'succeeded' GROUP BY data_source_id"
        ") r WHERE r.data_source_id = s.id"
    )


def downgrade() -> None:
    op.drop_column("data_source", "last_synced_at")
