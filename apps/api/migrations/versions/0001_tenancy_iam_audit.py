"""Tenancy, identity and audit foundation with row-level security.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import APP_ROLE, enable_tenant_rls, grant_dml

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

ROLES = ("owner", "admin", "marketer", "approver", "analyst", "viewer")


def _ts() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(  # APP_ROLE is a module constant, not input
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') "  # noqa: S608
        f"THEN CREATE ROLE {APP_ROLE} NOLOGIN; END IF; END $$"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    # Empty setting -> NULL -> every policy comparison is NULL -> no rows (default deny).
    op.execute(
        "CREATE FUNCTION mos_current_org() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$"
    )
    op.execute(
        "CREATE FUNCTION mos_current_user() RETURNS uuid LANGUAGE sql STABLE AS "
        "$$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$"
    )

    op.create_table(
        "organization",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("legal_name", sa.String(300)),
        sa.Column("default_currency", sa.String(3), nullable=False),
        sa.Column("region", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("data_realm", sa.String(10), nullable=False),
        *_ts(),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'deleted')", name="ck_organization_status"
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name="ck_organization_data_realm"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_organization"),
    )
    op.create_table(
        "brand",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("organization_id", sa.Uuid, nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("default_language", sa.String(16), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        *_ts(),
        sa.PrimaryKeyConstraint("id", name="pk_brand"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_brand_organization_id_organization",
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_brand_organization_id_id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_brand_organization_id_name"),
        sa.CheckConstraint("status IN ('active', 'archived')", name="ck_brand_status"),
    )
    op.create_index("ix_brand_organization_id", "brand", ["organization_id"])

    op.create_table(
        "app_user",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("oidc_issuer", sa.String(300), nullable=False),
        sa.Column("oidc_subject", sa.String(300), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("status", sa.String(20), nullable=False),
        *_ts(),
        sa.PrimaryKeyConstraint("id", name="pk_app_user"),
        sa.UniqueConstraint(
            "oidc_issuer", "oidc_subject", name="uq_app_user_oidc_issuer_oidc_subject"
        ),
    )
    op.create_index("ix_app_user_email", "app_user", ["email"])

    op.create_table(
        "membership",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("organization_id", sa.Uuid, nullable=False),
        sa.Column("user_id", sa.Uuid, nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("brand_ids", postgresql.ARRAY(sa.Uuid)),
        sa.Column("status", sa.String(20), nullable=False),
        *_ts(),
        sa.PrimaryKeyConstraint("id", name="pk_membership"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_membership_organization_id_organization",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name="fk_membership_user_id_app_user"
        ),
        sa.UniqueConstraint(
            "organization_id", "user_id", name="uq_membership_organization_id_user_id"
        ),
        sa.CheckConstraint(f"role IN {ROLES}", name="ck_membership_role"),
        sa.CheckConstraint(
            "status IN ('invited', 'active', 'revoked')", name="ck_membership_status"
        ),
    )
    op.create_index("ix_membership_organization_id", "membership", ["organization_id"])
    op.create_index("ix_membership_user_id", "membership", ["user_id"])

    op.create_table(
        "audit_event",
        sa.Column("id", sa.Uuid, nullable=False),
        sa.Column("organization_id", sa.Uuid, nullable=False),
        sa.Column("seq", sa.BigInteger, nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("actor_type", sa.String(20), nullable=False),
        sa.Column("actor_id", sa.Uuid),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(60), nullable=False),
        sa.Column("entity_id", sa.Uuid),
        sa.Column("data", postgresql.JSONB, nullable=False),
        sa.Column("trace_id", sa.String(64)),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_event"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            ondelete="CASCADE",
            name="fk_audit_event_organization_id_organization",
        ),
        sa.UniqueConstraint("organization_id", "seq", name="uq_audit_event_organization_id_seq"),
    )
    op.create_index("ix_audit_event_organization_id", "audit_event", ["organization_id"])

    # --- Row-level security -------------------------------------------------------
    # organization: visible when it is the current org, or the current user is a member.
    op.execute("ALTER TABLE organization ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE organization FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON organization "
        "USING (id = mos_current_org()) WITH CHECK (id = mos_current_org())"
    )
    op.execute(
        "CREATE POLICY member_read ON organization FOR SELECT USING ("
        "id IN (SELECT organization_id FROM membership "
        "WHERE user_id = mos_current_user() AND status = 'active'))"
    )
    for table in ("brand", "membership", "audit_event"):
        enable_tenant_rls(table)
    # A user can list their own memberships across organizations (org switcher).
    op.execute(
        "CREATE POLICY own_memberships ON membership FOR SELECT USING (user_id = mos_current_user())"
    )

    # --- Grants -------------------------------------------------------------------
    for table in ("organization", "brand", "membership", "app_user"):
        grant_dml(table)
    grant_dml("audit_event", append_only=True)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS member_read ON organization")
    for table in ("audit_event", "membership", "app_user", "brand", "organization"):
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS mos_current_user()")
    op.execute("DROP FUNCTION IF EXISTS mos_current_org()")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
