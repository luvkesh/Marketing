"""second approver

Who may approve their own content (owner 2026-12-30, ADR-047): a Super Admin may; a member
whose role holds the approve right may, unless the business asks for a second person
(``organization.second_approver``); a role that may only ask never approves. Agents never
approve their own work.

Expand only. The downgrade removes the setting.

Revision ID: 0507
Revises: 0506
"""

import sqlalchemy as sa
from alembic import op

revision = "0507"
down_revision = "0506"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organization",
        sa.Column("second_approver", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("organization", "second_approver")
