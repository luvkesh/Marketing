"""who a platform sign-in belongs to

Google's and Meta's revocation endpoints withdraw everything a person granted the app, not
one token, so revoking one organization's sign-in would also cut off every other
organization (or brand) where the same person signed in. ``subject_hash`` records whose
grant a sign-in is (a keyed hash of the provider's user id, never the id itself), and
``mos_sign_in_holders`` counts the other sign-ins of that person across every organization.
It returns only a number, so no tenant can read another's rows through it.

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

FUNCTION = "mos_sign_in_holders(text, text, uuid)"


def upgrade() -> None:
    op.add_column("integration_credential", sa.Column("subject_hash", sa.String(64)))
    op.create_index(
        "ix_integration_credential_subject",
        "integration_credential",
        ["provider", "subject_hash"],
        postgresql_where=sa.text("subject_hash IS NOT NULL"),
    )
    # The function runs as its owner (the role running migrations). The table forces row
    # security on its owner too, so the owner gets a read policy of its own; it owns the
    # table and could switch row security off anyway.
    op.execute(
        "CREATE POLICY sign_in_holders ON integration_credential FOR SELECT TO CURRENT_USER "
        "USING (true)"
    )
    op.execute(
        """
        CREATE FUNCTION mos_sign_in_holders(p_provider text, p_subject_hash text, p_except uuid)
        RETURNS integer
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT count(*)::integer FROM public.integration_credential
            WHERE provider = p_provider AND subject_hash = p_subject_hash AND id <> p_except
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP POLICY sign_in_holders ON integration_credential")
    op.drop_index("ix_integration_credential_subject", "integration_credential")
    op.drop_column("integration_credential", "subject_hash")
