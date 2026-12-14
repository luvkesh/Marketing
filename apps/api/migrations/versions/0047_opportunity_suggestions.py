"""opportunity suggestions

A person's request for the opportunity analyst (backlog 3.3.3): opportunity_suggestion keeps
the optional focus, the active findings the agent was given (1 to 50), the workflow and the
agent's run, its summary, gaps and confidence, and its candidate opportunities, which people
accept or reject one by one. An accepted candidate becomes a content_opportunity in the
person's name (scored by code), which now names the agent run that proposed it
(proposed_by_execution_id). Suggestions are never deleted by the app.

Revision ID: 0047
Revises: 0046
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "opportunity_suggestion",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("focus", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("finding_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.String(length=6), nullable=True),
        sa.Column("candidates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_opportunity_suggestion_realm_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_opportunity_suggestion_answered_has_run"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_opportunity_suggestion_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'analysing', 'answered', 'failed')",
            name=op.f("ck_opportunity_suggestion_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(finding_ids) BETWEEN 1 AND 50",
            name=op.f("ck_opportunity_suggestion_findings_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f(
                "fk_opportunity_suggestion_organization_id_agent_execution_id_agent_execution"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_opportunity_suggestion_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_opportunity_suggestion_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_opportunity_suggestion_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opportunity_suggestion")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_opportunity_suggestion_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_opportunity_suggestion_brand",
        "opportunity_suggestion",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_opportunity_suggestion_organization_id"),
        "opportunity_suggestion",
        ["organization_id"],
        unique=False,
    )
    op.add_column(
        "content_opportunity", sa.Column("proposed_by_execution_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_content_opportunity_organization_id_proposed_by_execution_id_agent_execution"),
        "content_opportunity",
        "agent_execution",
        ["organization_id", "proposed_by_execution_id"],
        ["organization_id", "id"],
    )
    enable_tenant_rls("opportunity_suggestion")
    grant_purge("opportunity_suggestion")
    grant_dml("opportunity_suggestion", delete=False)


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_content_opportunity_organization_id_proposed_by_execution_id_agent_execution"),
        "content_opportunity",
        type_="foreignkey",
    )
    op.drop_column("content_opportunity", "proposed_by_execution_id")
    op.drop_index(
        op.f("ix_opportunity_suggestion_organization_id"), table_name="opportunity_suggestion"
    )
    op.drop_index("ix_opportunity_suggestion_brand", table_name="opportunity_suggestion")
    op.drop_table("opportunity_suggestion")
