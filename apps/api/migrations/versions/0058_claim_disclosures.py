"""claim disclosures

``approved_claim.disclosure`` (backlog 4.4.1, part 2): the words that must appear wherever
the claim is used, such as "T&Cs apply", approved together with the claim. QA fails master
content and channel adaptations that name the claim without them. Nullable, so no backfill.

Revision ID: 0058
Revises: 0057
"""

import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("approved_claim", sa.Column("disclosure", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("approved_claim", "disclosure")
