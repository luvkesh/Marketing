"""A week's review is made again in place when late data changes its numbers
(``mos.marketing_review.make``, owner's ask 2026-12-27): the app may update its facts,
actions, method and ``updated_at``, and nothing else (week, realm, brand and who made it stay).
Expand only; the downgrade takes the right back.

Revision ID: 0426
Revises: 0425
"""

from alembic import op

from mos.core.rls import APP_ROLE

revision = "0426"
down_revision = "0425"
branch_labels = None
depends_on = None

COLUMNS = "facts, actions, method, updated_at"


def upgrade() -> None:
    op.execute(f"GRANT UPDATE ({COLUMNS}) ON marketing_review TO {APP_ROLE}")  # nosemgrep


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ({COLUMNS}) ON marketing_review FROM {APP_ROLE}")  # nosemgrep
