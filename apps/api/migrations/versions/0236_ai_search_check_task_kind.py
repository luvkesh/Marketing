"""ai search check as a scheduled task kind

``ai_search_check`` joins the kinds a scheduled task can have (backlog AS.4).

Revision ID: 0236
Revises: 0235
"""

from alembic import op

revision = "0236"
down_revision = "0235"
branch_labels = None
depends_on = None

BEFORE = "'results_report', 'trend_check', 'research_question', 'weekly_review', 'approval_digest'"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.create_check_constraint(
        op.f("ck_scheduled_task_kind_valid"),
        "scheduled_task",
        f"kind IN ({BEFORE}, 'ai_search_check')",
    )


def downgrade() -> None:
    # Tasks of the new kind may exist: the old rule is added without checking old rows.
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.execute(
        "ALTER TABLE scheduled_task ADD CONSTRAINT ck_scheduled_task_kind_valid CHECK "
        f"(kind IN ({BEFORE})) NOT VALID"
    )
