"""the relay records why it set an outbox event aside

One event the relay can never deliver (its own content does not make a request) used to
fail its whole batch on every try, so no later event of any organization was delivered.
The relay now marks such an event relayed with the reason in ``relay_error`` and goes on.
It may write that column on the rows it may already mark, and nothing else.

Revision ID: 0152
Revises: 0151
"""

import sqlalchemy as sa
from alembic import op

revision = "0152"
down_revision = "0151"
branch_labels = None
depends_on = None

RELAY_ROLE = "mos_relay"


def upgrade() -> None:
    op.add_column("outbox_event", sa.Column("relay_error", sa.String(300), nullable=True))
    op.execute(f"GRANT UPDATE (relay_error) ON outbox_event TO {RELAY_ROLE}")
    # The few events set aside, for an operator to find.
    op.create_index(
        "ix_outbox_event_set_aside",
        "outbox_event",
        ["id"],
        unique=False,
        postgresql_where=sa.text("relay_error IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_event_set_aside", table_name="outbox_event")
    op.execute(f"REVOKE UPDATE (relay_error) ON outbox_event FROM {RELAY_ROLE}")
    op.drop_column("outbox_event", "relay_error")
