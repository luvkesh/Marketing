"""A tracked link can be made for one planned post (the morning page's "what each post
brought in"): ``tracked_link.calendar_entry_id``, optional, the entry of the brand it
belongs to. Orders whose visit came through the link are then the post's. Expand only:
a nullable column with its foreign key and index; the downgrade drops them.

Revision ID: 0435
Revises: 0426
"""

import sqlalchemy as sa
from alembic import op

revision = "0435"
down_revision = "0426"
branch_labels = None
depends_on = None

FK = "fk_tracked_link_calendar_entry"


def upgrade() -> None:
    op.add_column("tracked_link", sa.Column("calendar_entry_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        FK,
        "tracked_link",
        "calendar_entry",
        ["organization_id", "brand_id", "calendar_entry_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_index(
        "ix_tracked_link_calendar_entry",
        "tracked_link",
        ["organization_id", "calendar_entry_id"],
        postgresql_where=sa.text("calendar_entry_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_tracked_link_calendar_entry", table_name="tracked_link")
    op.drop_constraint(FK, "tracked_link", type_="foreignkey")
    op.drop_column("tracked_link", "calendar_entry_id")
