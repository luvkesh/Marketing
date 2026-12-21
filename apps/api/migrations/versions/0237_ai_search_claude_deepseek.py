"""ai search: claude and deepseek join the assistants asked

Revision ID: 0237
Revises: 0236
"""

from alembic import op

revision = "0237"
down_revision = "0236"
branch_labels = None
depends_on = None

BEFORE = "'chatgpt', 'gemini', 'perplexity'"
NAME = "ck_ai_search_answer_provider_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "ai_search_answer", type_="check")
    op.create_check_constraint(
        op.f(NAME), "ai_search_answer", f"provider IN ({BEFORE}, 'claude', 'deepseek')"
    )


def downgrade() -> None:
    # Answers of the two new assistants may exist: the old rule is added without checking
    # old rows, so no answer is lost.
    op.drop_constraint(op.f(NAME), "ai_search_answer", type_="check")
    op.execute(
        f"ALTER TABLE ai_search_answer ADD CONSTRAINT {NAME} CHECK "
        f"(provider IN ({BEFORE})) NOT VALID"
    )
