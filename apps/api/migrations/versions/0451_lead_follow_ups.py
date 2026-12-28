"""lead follow ups

Lead Hunter part 2: a follow-up time and note on each lead (``follow_up_at``,
``follow_up_note``; a note needs a time), an alert kind ``lead_follow_up``, and
``mos_lead_hunt_orgs``: the organizations with comments, messages or sign-ups stored in the
last day, or a follow-up due, for the ``LeadHunts`` job. It runs as its owner and returns
organization ids only; row security binds the owner too (FORCE), so the owner gets read
policies of its own on the three tables, as in migration 0134. Expand only.

Revision ID: 0451
Revises: 0450
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE

revision = "0451"
down_revision = "0450"
branch_labels = None
depends_on = None

OLD_KINDS = "'approval_waiting', 'budget_limit', 'competitor_change', 'complaint_review', 'summary'"
NEW_KINDS = OLD_KINDS + ", 'lead_follow_up'"
READ_TABLES = ("community_comment", "consent_event", "lead")

ORGS = "mos_lead_hunt_orgs(integer)"
ORGS_SQL = """
CREATE FUNCTION mos_lead_hunt_orgs(max_orgs integer) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT organization_id FROM (
        SELECT organization_id FROM public.community_comment
        WHERE created_at >= now() - interval '1 day'
        UNION
        SELECT organization_id FROM public.consent_event
        WHERE recorded_at >= now() - interval '1 day'
        UNION
        SELECT organization_id FROM public.lead
        WHERE follow_up_at IS NOT NULL AND follow_up_at <= now()
            AND follow_up_at >= now() - interval '7 days'
    ) AS active
    ORDER BY organization_id
    LIMIT greatest(max_orgs, 0)
$$
"""


def _kinds(kinds: str, *, not_valid: bool = False) -> None:
    op.drop_constraint(op.f("ck_alert_kind_valid"), "alert", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_kind_valid"), "alert", f"kind IN ({kinds})", postgresql_not_valid=not_valid
    )


def upgrade() -> None:
    op.add_column("lead", sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("lead", sa.Column("follow_up_note", sa.String(length=300), nullable=True))
    op.create_check_constraint(
        op.f("ck_lead_note_has_time"), "lead", "follow_up_note IS NULL OR follow_up_at IS NOT NULL"
    )
    op.create_index(
        "ix_lead_follow_up",
        "lead",
        ["organization_id", "brand_id", "follow_up_at"],
        postgresql_where=sa.text("follow_up_at IS NOT NULL"),
    )
    _kinds(NEW_KINDS)
    for table in READ_TABLES:
        op.execute(
            f"CREATE POLICY lead_hunt_owner ON {table} FOR SELECT TO CURRENT_USER USING (true)"
        )
    op.execute(ORGS_SQL)
    op.execute(f"REVOKE ALL ON FUNCTION {ORGS} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ORGS} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ORGS}")
    for table in READ_TABLES:
        op.execute(f"DROP POLICY lead_hunt_owner ON {table}")
    # Alerts of the new kind are kept: the old check holds for new rows only.
    _kinds(OLD_KINDS, not_valid=True)
    op.drop_index("ix_lead_follow_up", table_name="lead")
    op.drop_constraint(op.f("ck_lead_note_has_time"), "lead", type_="check")
    op.drop_column("lead", "follow_up_note")
    op.drop_column("lead", "follow_up_at")
