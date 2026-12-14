"""community triage

``community_triage`` (backlog 5.6.1 part 2, 5.6.2 part 2): a person's request for the
community manager agent to sort the new comments and suggest replies, with what it suggested
for each. ``community_comment`` gains the suggestion: the request that made it, the agent's
note and confidence, and a reply for a person to edit and send. Never deleted by the app.

Revision ID: 0065
Revises: 0064
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "community_triage",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("comment_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_community_triage_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_community_triage_answered_has_run"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_community_triage_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'analysing', 'answered', 'failed')",
            name=op.f("ck_community_triage_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(comment_ids) BETWEEN 1 AND 50",
            name=op.f("ck_community_triage_comments_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_community_triage_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_community_triage_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_community_triage_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_community_triage_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_triage")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_community_triage_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_community_triage_brand", "community_triage", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_community_triage_organization_id"),
        "community_triage",
        ["organization_id"],
        unique=False,
    )
    op.add_column("community_comment", sa.Column("triage_id", sa.Uuid(), nullable=True))
    op.add_column(
        "community_comment", sa.Column("suggestion_note", sa.String(length=500), nullable=True)
    )
    op.add_column(
        "community_comment", sa.Column("suggestion_confidence", sa.String(length=6), nullable=True)
    )
    op.add_column(
        "community_comment", sa.Column("suggested_reply", sa.String(length=10000), nullable=True)
    )
    enable_tenant_rls("community_triage")
    grant_purge("community_triage")
    grant_dml("community_triage", delete=False)
    op.create_foreign_key(
        op.f("fk_community_comment_organization_id_brand_id_triage_id_community_triage"),
        "community_comment",
        "community_triage",
        ["organization_id", "brand_id", "triage_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_community_comment_suggestion_has_triage"),
        "community_comment",
        "(suggested_reply IS NULL AND suggestion_note IS NULL "
        "AND suggestion_confidence IS NULL) OR triage_id IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_community_comment_suggestion_confidence_valid"),
        "community_comment",
        "suggestion_confidence IS NULL OR suggestion_confidence IN ('low', 'medium', 'high')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_community_comment_suggestion_confidence_valid"), "community_comment", type_="check"
    )
    op.drop_constraint(
        op.f("ck_community_comment_suggestion_has_triage"), "community_comment", type_="check"
    )
    op.drop_constraint(
        op.f("fk_community_comment_organization_id_brand_id_triage_id_community_triage"),
        "community_comment",
        type_="foreignkey",
    )
    op.drop_column("community_comment", "suggested_reply")
    op.drop_column("community_comment", "suggestion_confidence")
    op.drop_column("community_comment", "suggestion_note")
    op.drop_column("community_comment", "triage_id")
    op.drop_index(op.f("ix_community_triage_organization_id"), table_name="community_triage")
    op.drop_index("ix_community_triage_brand", table_name="community_triage")
    op.drop_table("community_triage")
