"""a campaign names the campaign it repeats

``campaign.repeated_from_id``: the campaign of the same brand a campaign was made again
from (reuse what worked). Nullable; nothing existing changes.

Revision ID: 0271
Revises: 0270
"""

import sqlalchemy as sa
from alembic import op

revision = "0271"
down_revision = "0270"
branch_labels = None
depends_on = None

FK = "fk_campaign_repeated_from"


def upgrade() -> None:
    op.add_column("campaign", sa.Column("repeated_from_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        FK,
        "campaign",
        "campaign",
        ["organization_id", "brand_id", "repeated_from_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_index("ix_campaign_repeated_from", "campaign", ["repeated_from_id"])


def downgrade() -> None:
    op.drop_index("ix_campaign_repeated_from", table_name="campaign")
    op.drop_constraint(FK, "campaign", type_="foreignkey")
    op.drop_column("campaign", "repeated_from_id")
