"""research questions

A person's question for the research agent (backlog 3.1.5): research_question keeps the
question, the sources the agent was given (1 to 30), the workflow and the agent's run, its
summary, gaps and confidence, and its findings as proposals that people accept or reject one
by one. An accepted proposal becomes a research_finding recorded in the person's name, which
now names the agent run that proposed it (proposed_by_execution_id). Questions are never
deleted by the app.

Revision ID: 0046
Revises: 0045
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_question",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("source_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.String(length=6), nullable=True),
        sa.Column("proposals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_research_question_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_research_question_answered_has_run"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_research_question_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'researching', 'answered', 'failed')",
            name=op.f("ck_research_question_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(source_ids) BETWEEN 1 AND 30",
            name=op.f("ck_research_question_sources_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_research_question_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_research_question_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_research_question_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_research_question_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_question")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_research_question_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_research_question_brand", "research_question", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_research_question_organization_id"),
        "research_question",
        ["organization_id"],
        unique=False,
    )
    op.add_column(
        "research_finding", sa.Column("proposed_by_execution_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_research_finding_organization_id_proposed_by_execution_id_agent_execution"),
        "research_finding",
        "agent_execution",
        ["organization_id", "proposed_by_execution_id"],
        ["organization_id", "id"],
    )
    enable_tenant_rls("research_question")
    grant_purge("research_question")
    grant_dml("research_question", delete=False)


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_research_finding_organization_id_proposed_by_execution_id_agent_execution"),
        "research_finding",
        type_="foreignkey",
    )
    op.drop_column("research_finding", "proposed_by_execution_id")
    op.drop_index(op.f("ix_research_question_organization_id"), table_name="research_question")
    op.drop_index("ix_research_question_brand", table_name="research_question")
    op.drop_table("research_question")
