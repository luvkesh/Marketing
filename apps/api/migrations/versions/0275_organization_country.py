"""organization country

``organization.country``: the ISO 3166-1 country the business works from. It decides how
plain numbers are grouped on screen and which calling code a phone number written without
one is given. Existing organizations keep India, which is what both were fixed to before.

Revision ID: 0275
Revises: 0290
"""

import sqlalchemy as sa
from alembic import op

revision = "0275"
down_revision = "0290"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organization",
        sa.Column("country", sa.String(2), nullable=False, server_default="IN"),
    )
    op.create_check_constraint(
        op.f("ck_organization_country_iso"), "organization", "country ~ '^[A-Z]{2}$'"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_organization_country_iso"), "organization", type_="check")
    op.drop_column("organization", "country")
