"""integration account tracked urls

``integration_account.tracked_urls`` (backlog 6.3.1): pages of the account's site its reads
cover beside the site itself. A Core Web Vitals account reads its origin and these pages
each day. Expand only: existing accounts track none.

Revision ID: 0075
Revises: 0074
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "integration_account",
        sa.Column(
            "tracked_urls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_integration_account_tracked_urls_list"),
        "integration_account",
        "jsonb_typeof(tracked_urls) = 'array' AND jsonb_array_length(tracked_urls) <= 50",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_integration_account_tracked_urls_list"), "integration_account", type_="check"
    )
    op.drop_column("integration_account", "tracked_urls")
