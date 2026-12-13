"""agent execution checks

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

# Hybrid executions record their deterministic findings; no other template has any.
CHECKS = "(runtime_template = 'hybrid') = (checks IS NOT NULL)"


def upgrade() -> None:
    op.add_column(
        "agent_execution",
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_agent_execution_checks_iff_hybrid"), "agent_execution", CHECKS
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_agent_execution_checks_iff_hybrid"), "agent_execution", type_="check"
    )
    op.drop_column("agent_execution", "checks")
