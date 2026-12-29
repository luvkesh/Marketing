"""assistant screen

Chief Mo's on-screen pointers. ``assistant_message.screen``: on a person's message, the outline
of the page they were on when they wrote (headings, buttons, links, tabs and field labels, each
with a reference, never what is typed in a field) and the last pages they opened in that tab.
``assistant_message.highlight``: on a reply, the element of that outline it points at.

Expand only. The downgrade removes both columns.

Revision ID: 0505
Revises: 0495
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0505"
down_revision = "0495"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assistant_message", sa.Column("screen", postgresql.JSONB(), nullable=True))
    op.add_column("assistant_message", sa.Column("highlight", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("assistant_message", "highlight")
    op.drop_column("assistant_message", "screen")
