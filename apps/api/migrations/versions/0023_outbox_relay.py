"""outbox relay

The relay reads every organization's events and marks them delivered. It logs in as a
member of its own role, ``mos_relay``, which may read ``outbox_event`` across tenants and
set ``relayed_at`` once, and nothing else. The app role stays append-only on the table.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

RELAY_ROLE = "mos_relay"


def upgrade() -> None:
    op.execute(  # RELAY_ROLE is a module constant, not input
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RELAY_ROLE}') "  # noqa: S608
        f"THEN CREATE ROLE {RELAY_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {RELAY_ROLE}")
    op.add_column(
        "outbox_event", sa.Column("relayed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_outbox_event_pending",
        "outbox_event",
        ["id"],
        unique=False,
        postgresql_where=sa.text("relayed_at IS NULL"),
    )
    op.execute(f"GRANT SELECT, UPDATE (relayed_at) ON outbox_event TO {RELAY_ROLE}")
    # Policies are permissive, so for the relay these widen tenant_isolation; other roles
    # are untouched. An event is marked once: only pending rows, only to a time.
    op.execute(f"CREATE POLICY relay_read ON outbox_event FOR SELECT TO {RELAY_ROLE} USING (true)")
    op.execute(
        f"CREATE POLICY relay_mark ON outbox_event FOR UPDATE TO {RELAY_ROLE} "
        "USING (relayed_at IS NULL) WITH CHECK (relayed_at IS NOT NULL)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY relay_mark ON outbox_event")
    op.execute("DROP POLICY relay_read ON outbox_event")
    op.execute(f"REVOKE SELECT, UPDATE ON outbox_event FROM {RELAY_ROLE}")
    op.drop_index("ix_outbox_event_pending", table_name="outbox_event")
    op.drop_column("outbox_event", "relayed_at")
    # Roles belong to the cluster, not this database, so the role itself stays (as mos_app).
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {RELAY_ROLE}")
