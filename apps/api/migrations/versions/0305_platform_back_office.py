"""platform back office reads

The operator's back office (``/admin``) shows each organization's people, plan and plan
history, usage and costs, and audit trail. The platform role (``mos_platform``, migration
0033) gets SELECT on the tables those pages read. Row-level security still scopes every one
of them to the organization the admin session is set to (one at a time), as for the app.

The organization list shows each one's plan, model spend this month and last activity
across all organizations. Rather than widen ``model_usage`` and ``audit_event`` to every
row for the role, three SECURITY DEFINER functions answer just those aggregates, callable by
the platform role only. ``organization_plan`` gets a read-only ``platform_read`` policy
(every reader of it filters by organization).

Revision ID: 0305
Revises: 0245
"""

from alembic import op

from mos.core.rls import ident

revision = "0305"
down_revision = "0245"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"
# Read for one organization at a time (tenant_isolation applies to the role).
READS = (
    "app_user",
    "invitation",
    "custom_role",
    "model_usage",
    "model_quota",
    "publication",
    "email_campaign",
    "email_message",
    "whatsapp_broadcast",
    "whatsapp_broadcast_message",
    "metric_observation",
    "action_request",
    "usage_statement",
)
FUNCTIONS = {
    "mos_platform_month_costs(timestamptz)": """
        CREATE FUNCTION mos_platform_month_costs(p_since timestamptz)
        RETURNS TABLE (organization_id uuid, currency text, cost_nanos bigint, calls bigint)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT organization_id, currency::text, sum(cost_nanos)::bigint, count(*)
            FROM public.model_usage WHERE created_at >= p_since
            GROUP BY organization_id, currency
        $$
    """,
    "mos_platform_last_activity()": """
        CREATE FUNCTION mos_platform_last_activity()
        RETURNS TABLE (organization_id uuid, occurred_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT DISTINCT ON (organization_id) organization_id, occurred_at
            FROM public.audit_event ORDER BY organization_id, seq DESC
        $$
    """,
}
# The functions run as their owner (the role running migrations); these tables force row
# security on their owner too, so the owner gets a read policy of its own (as in 0035).
OWNER_READS = ("model_usage", "audit_event")


def upgrade() -> None:
    for table in READS:
        op.execute(f"GRANT SELECT ON {ident(table)} TO {PLATFORM_ROLE}")  # nosemgrep
    op.execute(
        f"CREATE POLICY platform_read ON organization_plan FOR SELECT TO {PLATFORM_ROLE} "
        "USING (true)"
    )
    for table in OWNER_READS:
        op.execute(  # nosemgrep
            f"CREATE POLICY platform_overview ON {ident(table)} FOR SELECT TO CURRENT_USER "
            "USING (true)"
        )
    for signature, body in FUNCTIONS.items():
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {PLATFORM_ROLE}")


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    for table in OWNER_READS:
        op.execute(f"DROP POLICY platform_overview ON {ident(table)}")  # nosemgrep
    op.execute("DROP POLICY platform_read ON organization_plan")
    for table in READS:
        op.execute(f"REVOKE SELECT ON {ident(table)} FROM {PLATFORM_ROLE}")  # noqa: S608  # nosemgrep
