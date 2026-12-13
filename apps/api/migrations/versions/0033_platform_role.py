"""platform role

Platform admin (backlog 1.7.1): the operator lists organizations and suspends or resumes
them. The admin API logs in as a member of its own role, ``mos_platform``, which may read
organizations, brands, memberships and deletion requests across tenants, change an
organization's status between active and suspended only, and append to an organization's
audit log (RLS keeps that to the organization its session is set to). Nothing else.

Revision ID: 0033
Revises: 0032
"""

from alembic import op

from mos.core.rls import ident

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"
READS = ("organization", "brand", "membership", "org_deletion")


def upgrade() -> None:
    op.execute(  # PLATFORM_ROLE is a module constant, not input
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{PLATFORM_ROLE}') "  # noqa: S608
        f"THEN CREATE ROLE {PLATFORM_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {PLATFORM_ROLE}")
    for table in READS:
        op.execute(f"GRANT SELECT ON {ident(table)} TO {PLATFORM_ROLE}")  # nosemgrep
        # Policies are permissive: for this role they widen tenant_isolation to every row.
        op.execute(  # nosemgrep
            f"CREATE POLICY platform_read ON {ident(table)} FOR SELECT TO {PLATFORM_ROLE} USING (true)"
        )
    op.execute(f"GRANT UPDATE (status, updated_at) ON organization TO {PLATFORM_ROLE}")
    # Only between active and suspended: never to or from deleted. Restrictive, so it holds
    # on top of tenant_isolation (which would otherwise let any status through).
    op.execute(
        f"CREATE POLICY platform_status ON organization AS RESTRICTIVE FOR UPDATE "
        f"TO {PLATFORM_ROLE} "
        "USING (status IN ('active', 'suspended')) WITH CHECK (status IN ('active', 'suspended'))"
    )
    # Appends to one organization's chain at a time (tenant_isolation applies).
    op.execute(f"GRANT SELECT, INSERT ON audit_event TO {PLATFORM_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE SELECT, INSERT ON audit_event FROM {PLATFORM_ROLE}")
    op.execute("DROP POLICY platform_status ON organization")
    op.execute(f"REVOKE UPDATE (status, updated_at) ON organization FROM {PLATFORM_ROLE}")
    for table in READS:
        op.execute(f"DROP POLICY platform_read ON {ident(table)}")  # nosemgrep
        op.execute(f"REVOKE ALL ON {ident(table)} FROM {PLATFORM_ROLE}")  # nosemgrep
    # Roles belong to the cluster, not this database, so the role itself stays (as mos_app).
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {PLATFORM_ROLE}")
