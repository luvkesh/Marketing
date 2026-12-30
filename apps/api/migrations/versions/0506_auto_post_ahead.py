"""auto post ahead

One-click month approval, part 1 (owner 2026-12-30: "approve individual posts, multiple
together, or even an entire month in one click"). ``auto_post.ahead``: the AI team writes
the post to the end before anyone is asked (``mos.creative.ahead``): the main version is
written while the brief waits for its yes, the channel post while the main version waits,
and the AI picks the pictures. Every version still runs all its checks and is approved by a
person, in order.

Expand only. The downgrade removes the flag.

Revision ID: 0506
Revises: 0496
"""

import sqlalchemy as sa
from alembic import op

revision = "0506"
down_revision = "0496"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "auto_post",
        sa.Column("ahead", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("auto_post", "ahead")
