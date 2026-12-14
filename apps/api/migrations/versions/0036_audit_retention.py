"""the end of a deleted organization's retention

A deleted organization's audit log, its deletion requests and the nameless organization row
are kept for ten years after the purge (decided 2026-12-14), then removed. The purge role
gets no rights on those tables. It may only call two functions, which run as their owner
(the role running migrations): ``mos_retention_expired_orgs`` lists the organizations purged
more than ten years ago, and ``mos_end_retention`` removes what is kept of the session's
organization, and nothing at all unless that organization was purged more than ten years ago.
The check sits in the database, so no bug in the job can remove a younger audit log.

Revision ID: 0036
Revises: 0035
"""

from alembic import op

from mos.core.rls import PURGE_ROLE

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

EXPIRED_ORGS = "mos_retention_expired_orgs()"
END = "mos_end_retention()"


def upgrade() -> None:
    # Row security binds the owner too (FORCE). Listing needs every organization's deletion
    # requests, so the owner gets a read policy of its own there; removal works inside the
    # session's organization, which the existing tenant policy already admits.
    op.execute(
        "CREATE POLICY retention_owner ON org_deletion FOR SELECT TO CURRENT_USER USING (true)"
    )
    op.execute(
        """
        CREATE FUNCTION mos_retention_expired_orgs() RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT DISTINCT organization_id FROM public.org_deletion
            WHERE status = 'purged' AND purged_at < now() - interval '10 years'
            ORDER BY 1
        $$
        """
    )
    # Returns how many audit events went, or NULL when the organization is not due. The ten
    # years here and in the listing above are deletion.AUDIT_RETENTION_YEARS.
    op.execute(
        """
        CREATE FUNCTION mos_end_retention() RETURNS integer
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            org uuid := public.mos_current_org();
            removed integer;
        BEGIN
            IF org IS NULL THEN
                RAISE EXCEPTION 'no organization in this session';
            END IF;
            PERFORM 1 FROM public.org_deletion
            WHERE organization_id = org AND status = 'purged'
              AND purged_at < now() - interval '10 years'
            FOR UPDATE;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            DELETE FROM public.audit_event WHERE organization_id = org;
            GET DIAGNOSTICS removed = ROW_COUNT;
            DELETE FROM public.org_deletion WHERE organization_id = org;
            DELETE FROM public.organization WHERE id = org;
            RETURN removed;
        END
        $$
        """
    )
    for function in (EXPIRED_ORGS, END):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {PURGE_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {END}")
    op.execute(f"DROP FUNCTION {EXPIRED_ORGS}")
    op.execute("DROP POLICY retention_owner ON org_deletion")
