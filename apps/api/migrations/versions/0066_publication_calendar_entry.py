"""publication calendar entry

``publication.calendar_entry_id`` (backlog 5.4.7, part 2): the calendar entry of the
publication's adaptation (an adaptation's entry never changes), so the calendar can show
each entry's posts. Expand: added nullable, filled from ``channel_adaptation``, then made
required. The fill runs with row security not forced on the two tables for the statement
(the migration role owns them), and forced again after.

Revision ID: 0066
Revises: 0065
"""

import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("publication", sa.Column("calendar_entry_id", sa.Uuid(), nullable=True))
    for table in ("publication", "channel_adaptation"):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")  # nosemgrep
    op.execute(
        "UPDATE publication AS p SET calendar_entry_id = a.calendar_entry_id "
        "FROM channel_adaptation AS a WHERE a.id = p.adaptation_id "
        "AND p.calendar_entry_id IS NULL"
    )
    for table in ("publication", "channel_adaptation"):
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")  # nosemgrep
    op.alter_column("publication", "calendar_entry_id", nullable=False)
    op.create_index(
        "ix_publication_calendar_entry", "publication", ["calendar_entry_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_publication_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        "publication",
        "calendar_entry",
        ["organization_id", "brand_id", "calendar_entry_id"],
        ["organization_id", "brand_id", "id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_publication_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        "publication",
        type_="foreignkey",
    )
    op.drop_index("ix_publication_calendar_entry", table_name="publication")
    op.drop_column("publication", "calendar_entry_id")
