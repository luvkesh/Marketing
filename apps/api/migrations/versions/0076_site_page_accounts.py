"""site page accounts

``site.page_account_ids`` (backlog 6.3.2): the brand's Search Console and Google Analytics
accounts that read single pages of the site. A site change's page is added to their
tracked pages once it is live, so its numbers before and after can be compared. Expand
only: existing sites have none.

Revision ID: 0076
Revises: 0075
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "site",
        sa.Column(
            "page_account_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_site_page_accounts_list"),
        "site",
        "jsonb_typeof(page_account_ids) = 'array' AND jsonb_array_length(page_account_ids) <= 4",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_site_page_accounts_list"), "site", type_="check")
    op.drop_column("site", "page_account_ids")
