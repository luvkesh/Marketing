"""keyword questions

A research question names the agent that answers it (backlog 3.1.6): the market researcher
(every existing question) or the keyword analyst, which groups the queries of one Search
Console query report into clusters that become findings when people accept them.

Revision ID: 0049
Revises: 0048
"""

import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "research_question",
        sa.Column(
            "agent_key",
            sa.String(length=64),
            server_default="d2.market_researcher",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_research_question_agent_valid"),
        "research_question",
        "agent_key IN ('d2.market_researcher', 'd2.keyword_analyst')",
    )


def downgrade() -> None:
    # Keyword questions would read as the researcher's; refuse rather than mislabel them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_question "
        "WHERE agent_key <> 'd2.market_researcher') THEN RAISE EXCEPTION "
        "'keyword questions exist; remove them first'; END IF; END $$"
    )
    op.drop_constraint(op.f("ck_research_question_agent_valid"), "research_question", type_="check")
    op.drop_column("research_question", "agent_key")
