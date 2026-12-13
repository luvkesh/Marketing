"""auditor role

Audit chain verification (backlog 1.2.6): a scheduled job checks every organization's audit
hash chain. It logs in as a member of its own role, ``mos_auditor``, which may read the
organization list and every organization's audit events, and nothing else: no other table,
and no writes anywhere.

Revision ID: 0034
Revises: 0033
"""

from alembic import op

from mos.core.rls import ident

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

AUDITOR_ROLE = "mos_auditor"
READS = ("organization", "audit_event")


def upgrade() -> None:
    op.execute(  # AUDITOR_ROLE is a module constant, not input
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{AUDITOR_ROLE}') "  # noqa: S608
        f"THEN CREATE ROLE {AUDITOR_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {AUDITOR_ROLE}")
    for table in READS:
        op.execute(f"GRANT SELECT ON {ident(table)} TO {AUDITOR_ROLE}")  # nosemgrep
        # Permissive: for this role, reads see every organization's rows.
        op.execute(  # nosemgrep
            f"CREATE POLICY auditor_read ON {ident(table)} FOR SELECT TO {AUDITOR_ROLE} "
            "USING (true)"
        )


def downgrade() -> None:
    for table in READS:
        op.execute(f"DROP POLICY auditor_read ON {ident(table)}")  # nosemgrep
        op.execute(f"REVOKE ALL ON {ident(table)} FROM {AUDITOR_ROLE}")  # nosemgrep
    # Roles belong to the cluster, not this database, so the role itself stays (as mos_app).
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {AUDITOR_ROLE}")
