"""qa ai reviews

``qa_review.agent_execution_id`` (backlog 4.4.2): an AI review (stage ``final``) records the
reviewing agent's run, and only an AI review does (database check). One review per run
(unique), so recording the same run again finds it.

Revision ID: 0059
Revises: 0058
"""

import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qa_review", sa.Column("agent_execution_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_qa_review_organization_id_agent_execution_id_agent_execution"),
        "qa_review",
        "agent_execution",
        ["organization_id", "agent_execution_id"],
        ["organization_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_qa_review_ai_review_names_its_run"),
        "qa_review",
        "(stage = 'final') = (agent_execution_id IS NOT NULL)",
    )
    op.create_index(
        "uq_qa_review_agent_execution",
        "qa_review",
        ["agent_execution_id"],
        unique=True,
        postgresql_where=sa.text("agent_execution_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_qa_review_agent_execution", table_name="qa_review")
    op.drop_constraint(op.f("ck_qa_review_ai_review_names_its_run"), "qa_review", type_="check")
    op.drop_constraint(
        op.f("fk_qa_review_organization_id_agent_execution_id_agent_execution"),
        "qa_review",
        type_="foreignkey",
    )
    op.drop_column("qa_review", "agent_execution_id")
