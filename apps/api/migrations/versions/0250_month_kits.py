"""month kits: a month planned in one go

``month_kit`` (backlog 3.4.4, "Plan my month"): from one goal, the opportunity analyst
suggests ideas, the CMO strategist drafts a strategy for the month and the CMO monthly
planner drafts the calendar. The kit names the idea request and the strategy version, keeps
how each step went, and is approved or rejected once by a person.

``monthly_plan.month_kit_id``: the kit a plan was drafted for. Such a plan always waits for
a person and is decided with its kit.

Revision ID: 0250
Revises: 0150
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0250"
down_revision = "0150"
branch_labels = None
depends_on = None

FK_PLAN = "fk_monthly_plan_organization_id_brand_id_month_kit_id_month_kit"


def upgrade() -> None:
    op.create_table(
        "month_kit",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("objective_id", sa.Uuid(), nullable=False),
        sa.Column("entries_wanted", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("suggestion_id", sa.Uuid(), nullable=True),
        sa.Column("strategy_id", sa.Uuid(), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column(
            "outcome", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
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
            "(status IN ('applied', 'rejected')) = (decided_by IS NOT NULL)",
            name=op.f("ck_month_kit_decided_when_closed"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_month_kit_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'working', 'ready', 'applied', 'rejected', 'failed')",
            name=op.f("ck_month_kit_status_valid"),
        ),
        sa.CheckConstraint(
            "entries_wanted BETWEEN 1 AND 60", name=op.f("ck_month_kit_entries_wanted_range")
        ),
        sa.CheckConstraint(
            "extract(day from month) = 1", name=op.f("ck_month_kit_month_starts_on_day_one")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_month_kit_decided_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "strategy_id"],
            [
                "marketing_strategy.organization_id",
                "marketing_strategy.brand_id",
                "marketing_strategy.id",
            ],
            name=op.f("fk_month_kit_organization_id_brand_id_strategy_id_marketing_strategy"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "suggestion_id"],
            [
                "opportunity_suggestion.organization_id",
                "opportunity_suggestion.brand_id",
                "opportunity_suggestion.id",
            ],
            name=op.f("fk_month_kit_organization_id_brand_id_suggestion_id_opportunity_suggestion"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_month_kit_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            name=op.f("fk_month_kit_organization_id_objective_id_business_objective"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_month_kit_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_month_kit_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_month_kit")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_month_kit_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_month_kit_brand_month", "month_kit", ["brand_id", "month"], unique=False)
    op.create_index(
        op.f("ix_month_kit_organization_id"), "month_kit", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_month_kit_live",
        "month_kit",
        ["brand_id", "month"],
        unique=True,
        postgresql_where="status IN ('requested', 'working', 'ready')",
    )
    op.add_column("monthly_plan", sa.Column("month_kit_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_monthly_plan_month_kit_id"), "monthly_plan", ["month_kit_id"], unique=False
    )
    op.create_foreign_key(
        op.f(FK_PLAN),
        "monthly_plan",
        "month_kit",
        ["organization_id", "brand_id", "month_kit_id"],
        ["organization_id", "brand_id", "id"],
    )
    enable_tenant_rls("month_kit")
    grant_purge("month_kit")
    grant_dml("month_kit", delete=False)


def downgrade() -> None:
    op.drop_constraint(op.f(FK_PLAN), "monthly_plan", type_="foreignkey")
    op.drop_index(op.f("ix_monthly_plan_month_kit_id"), table_name="monthly_plan")
    op.drop_column("monthly_plan", "month_kit_id")
    op.drop_table("month_kit")
