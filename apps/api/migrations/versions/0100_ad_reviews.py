"""ad reviews

``ad_review`` (backlog 7.4.4): a person's request for the paid media agent, the running
campaigns it was given as they were, and what came of it. ``ad_decision.review_id`` and
``agent_notes``: a decision the agent proposed, for a person to approve or reject. Expand
only (both columns are nullable; existing decisions are people's).

Revision ID: 0100
Revises: 0099
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ad_review",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("campaigns", sa.Integer(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.String(length=6), nullable=True),
        sa.Column("dropped", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ad_review_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_ad_review_answered_has_run"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL", name=op.f("ck_ad_review_failed_has_reason")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'analysing', 'answered', 'failed')",
            name=op.f("ck_ad_review_status_valid"),
        ),
        sa.CheckConstraint("campaigns BETWEEN 1 AND 10", name=op.f("ck_ad_review_campaigns_range")),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_ad_review_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_review_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_ad_review_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_ad_review_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_review")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_ad_review_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_ad_review_brand", "ad_review", ["brand_id", "created_at"], unique=False)
    op.create_index(
        op.f("ix_ad_review_organization_id"), "ad_review", ["organization_id"], unique=False
    )
    op.add_column("ad_decision", sa.Column("review_id", sa.Uuid(), nullable=True))
    op.add_column(
        "ad_decision",
        sa.Column("agent_notes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_ad_decision_organization_id_brand_id_review_id_ad_review"),
        "ad_decision",
        "ad_review",
        ["organization_id", "brand_id", "review_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_ad_decision_review_by_agent"),
        "ad_decision",
        "review_id IS NULL OR proposed_by_type = 'agent'",
    )
    enable_tenant_rls("ad_review")
    grant_purge("ad_review")
    grant_dml("ad_review", delete=False)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_ad_decision_review_by_agent"), "ad_decision", type_="check")
    op.drop_constraint(
        op.f("fk_ad_decision_organization_id_brand_id_review_id_ad_review"),
        "ad_decision",
        type_="foreignkey",
    )
    op.drop_column("ad_decision", "agent_notes")
    op.drop_column("ad_decision", "review_id")
    op.drop_index(op.f("ix_ad_review_organization_id"), table_name="ad_review")
    op.drop_index("ix_ad_review_brand", table_name="ad_review")
    op.drop_table("ad_review")
