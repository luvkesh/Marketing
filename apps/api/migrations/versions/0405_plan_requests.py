"""plan requests

"Option to upgrade plan" on Plan & usage (owner, 2026-12-22). Paying online is not built yet
(backlog 9.2.3), so a business's Super Admin asks for a plan from the price list and the
platform operator puts the business on it from the back office. ``plan_request`` keeps each
ask; at most one is open per organization. The operator's role reads every organization's
open asks for the business list, and closes one when it sets the plan.

Revision ID: 0405
Revises: 0386
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0405"
down_revision = "0386"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"


def upgrade() -> None:
    op.create_table(
        "plan_request",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("plan", sa.String(length=40), nullable=False),
        sa.Column("price_list_version", sa.Integer(), nullable=False),
        sa.Column("from_plan", sa.String(length=40), nullable=False),
        sa.Column("billing", sa.String(length=8), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("closed_by", sa.String(length=320), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('open', 'done', 'withdrawn')", name=op.f("ck_plan_request_status_known")
        ),
        sa.CheckConstraint(
            "billing IN ('monthly', 'yearly')", name=op.f("ck_plan_request_billing_known")
        ),
        sa.CheckConstraint("plan ~ '^[a-z][a-z0-9_]+$'", name=op.f("ck_plan_request_plan_format")),
        sa.CheckConstraint(
            "(status = 'open') = (closed_at IS NULL)", name=op.f("ck_plan_request_closed_has_time")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_plan_request_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_request")),
    )
    op.create_index(op.f("ix_plan_request_organization_id"), "plan_request", ["organization_id"])
    op.create_index(
        "uq_plan_request_open",
        "plan_request",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    enable_tenant_rls("plan_request")
    grant_purge("plan_request")
    # An ask is closed (done or withdrawn), never deleted.
    grant_dml("plan_request", delete=False)
    # The operator closes an ask for the organization its session is set to, and reads every
    # organization's open asks for the business list (as organization_plan in 0305).
    op.execute(f"GRANT SELECT, UPDATE ON plan_request TO {PLATFORM_ROLE}")
    op.execute(
        f"CREATE POLICY platform_read ON plan_request FOR SELECT TO {PLATFORM_ROLE} USING (true)"
    )


def downgrade() -> None:
    # Plan & usage then has no way to ask for another plan; the operator still sets plans.
    op.execute("DROP POLICY platform_read ON plan_request")
    op.drop_index("uq_plan_request_open", table_name="plan_request")
    op.drop_index(op.f("ix_plan_request_organization_id"), table_name="plan_request")
    op.drop_table("plan_request")
