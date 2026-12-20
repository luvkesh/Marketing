"""the platform operator sees event delivery and sends a set-aside event again

The relay sets aside an event it can never deliver (migration 0213) and logs it. Until now
only someone with the database owner's login could see those events or deliver one again
after fixing its cause. The platform role may now read ``outbox_event`` across
organizations (delivery state only is served: no event data) and return an event that was
set aside to pending, within the organization its session is set to, and nothing else:
never a delivered event, and never any other column.

Revision ID: 0216
Revises: 0213
"""

from alembic import op

revision = "0216"
down_revision = "0213"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"


def upgrade() -> None:
    op.execute(f"GRANT SELECT, UPDATE (relayed_at, relay_error) ON outbox_event TO {PLATFORM_ROLE}")
    # Permissive: for this role it widens tenant_isolation to every row.
    op.execute(
        f"CREATE POLICY platform_read ON outbox_event FOR SELECT TO {PLATFORM_ROLE} USING (true)"
    )
    # Restrictive, so it holds on top of tenant_isolation: only an event that was set
    # aside, and only back to pending.
    op.execute(
        f"CREATE POLICY platform_redeliver ON outbox_event AS RESTRICTIVE FOR UPDATE "
        f"TO {PLATFORM_ROLE} USING (relay_error IS NOT NULL) "
        "WITH CHECK (relayed_at IS NULL AND relay_error IS NULL)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY platform_redeliver ON outbox_event")
    op.execute("DROP POLICY platform_read ON outbox_event")
    op.execute(f"REVOKE ALL ON outbox_event FROM {PLATFORM_ROLE}")
