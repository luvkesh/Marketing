"""monthly plans

The CMO planner's month of calendar entries (backlog 3.4.3): monthly_plan keeps the month,
how many entries were wanted and the team's constraints, the workflow, the planner's
execution and attempts (at most 2: one retry with the refused items' issues), its summary
and items (each with the issues the calendar's rules found), the Brand Guardian's review,
the Action Gateway request (calendar.plan_month), and what became of it. One plan at work
per brand and month (partial unique index). calendar_entry gains plan_id. Plans are never
deleted by the app.

Revision ID: 0045
Revises: 0044
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "monthly_plan",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("entries_wanted", sa.Integer(), nullable=False),
        sa.Column("constraints", postgresql.ARRAY(sa.String(length=300)), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("planner_execution_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "review", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status IN ('applied', 'rejected')) OR decided_by IS NULL",
            name=op.f("ck_monthly_plan_decided_when_closed"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_monthly_plan_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'drafting', 'escalated', 'proposed', 'applied', 'rejected', 'refused', 'failed')",
            name=op.f("ck_monthly_plan_status_valid"),
        ),
        sa.CheckConstraint("attempts BETWEEN 0 AND 2", name=op.f("ck_monthly_plan_attempts_range")),
        sa.CheckConstraint(
            "entries_wanted BETWEEN 1 AND 60", name=op.f("ck_monthly_plan_entries_wanted_range")
        ),
        sa.CheckConstraint(
            "extract(day from month) = 1", name=op.f("ck_monthly_plan_month_starts_on_day_one")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_monthly_plan_decided_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_monthly_plan_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_monthly_plan_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "planner_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_monthly_plan_organization_id_planner_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_monthly_plan_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_monthly_plan_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monthly_plan")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_monthly_plan_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_monthly_plan_brand_month", "monthly_plan", ["brand_id", "month"], unique=False
    )
    op.create_index(
        op.f("ix_monthly_plan_organization_id"), "monthly_plan", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_monthly_plan_open",
        "monthly_plan",
        ["brand_id", "month"],
        unique=True,
        postgresql_where="status IN ('requested', 'drafting')",
    )
    op.add_column("calendar_entry", sa.Column("plan_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_calendar_entry_organization_id_brand_id_plan_id_monthly_plan"),
        "calendar_entry",
        "monthly_plan",
        ["organization_id", "brand_id", "plan_id"],
        ["organization_id", "brand_id", "id"],
    )
    enable_tenant_rls("monthly_plan")
    grant_purge("monthly_plan")
    grant_dml("monthly_plan", delete=False)


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_calendar_entry_organization_id_brand_id_plan_id_monthly_plan"),
        "calendar_entry",
        type_="foreignkey",
    )
    op.drop_column("calendar_entry", "plan_id")
    op.drop_index(
        "uq_monthly_plan_open",
        table_name="monthly_plan",
        postgresql_where="status IN ('requested', 'drafting')",
    )
    op.drop_index(op.f("ix_monthly_plan_organization_id"), table_name="monthly_plan")
    op.drop_index("ix_monthly_plan_brand_month", table_name="monthly_plan")
    op.drop_table("monthly_plan")
