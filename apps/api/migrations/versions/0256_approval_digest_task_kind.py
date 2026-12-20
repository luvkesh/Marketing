"""approval digest task kind

``approval_digest`` as a scheduled task kind (backlog I.1.3 part 2): a person's own daily
email of what waits for their approval. The kind check is widened; going back puts the old
check on again as NOT VALID, so tasks of the new kind stay as they are (no data loss).

Revision ID: 0256
Revises: 0275
"""

from alembic import op

revision = "0256"
down_revision = "0275"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.create_check_constraint(
        op.f("ck_scheduled_task_kind_valid"),
        "scheduled_task",
        "kind IN ('results_report', 'trend_check', 'research_question', 'weekly_review', "
        "'approval_digest')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.execute(
        "ALTER TABLE scheduled_task ADD CONSTRAINT ck_scheduled_task_kind_valid CHECK "
        "(kind IN ('results_report', 'trend_check', 'research_question', 'weekly_review')) "
        "NOT VALID"
    )
