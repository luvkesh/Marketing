"""purge role

Purging a deleted organization's data (backlog 1.7.2) needs DELETE on tables the app role
may only append to. The purge logs in as a member of its own role, ``mos_purge``, which may
read and delete rows of tenant tables, and nothing else. Tenant isolation (RLS) still
applies, so a purge reaches only the organization its session is set to. The audit log,
``org_deletion`` and the ``organization`` row are kept, so the purge has no rights on them.

Every later tenant table must call ``mos.core.rls.grant_purge`` (a test fails otherwise).

Revision ID: 0032
Revises: 0031
"""

from alembic import op

from mos.core.rls import PURGE_ROLE, grant_purge, ident

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

# Every tenant table at this revision except the kept ones (audit_event, org_deletion and
# organization itself).
TABLES = (
    "action_execution",
    "action_request",
    "agent_execution",
    "approval",
    "approved_claim",
    "audience_segment",
    "autonomy_setting",
    "brand",
    "business_objective",
    "company_profile_version",
    "competitor",
    "data_export",
    "data_source",
    "guideline_section_version",
    "integration_account",
    "integration_credential",
    "integration_sign_in",
    "invitation",
    "knowledge_chunk",
    "knowledge_document",
    "kpi_target",
    "market",
    "membership",
    "metric_calculation",
    "metric_observation",
    "model_quota",
    "model_transcript",
    "model_usage",
    "objective_weight",
    "objective_weight_set",
    "outbox_event",
    "pause_switch",
    "policy_set",
    "product",
    "sync_run",
    "task",
    "task_dependency",
    "verified_business_fact",
    "workflow_instance",
)


def upgrade() -> None:
    op.execute(  # PURGE_ROLE is a module constant, not input
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{PURGE_ROLE}') "  # noqa: S608
        f"THEN CREATE ROLE {PURGE_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {PURGE_ROLE}")
    for table in TABLES:
        grant_purge(table)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"REVOKE SELECT, DELETE ON {ident(table)} FROM {PURGE_ROLE}")  # nosemgrep
    # Roles belong to the cluster, not this database, so the role itself stays (as mos_app).
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {PURGE_ROLE}")
