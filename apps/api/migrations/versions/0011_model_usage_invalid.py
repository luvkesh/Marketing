"""model usage: the invalid status (structured output that did not validate)

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_OLD_STATUSES = "status IN ('succeeded', 'refused', 'failed', 'rejected')"
_NEW_STATUSES = "status IN ('succeeded', 'refused', 'invalid', 'failed', 'rejected')"
_OLD_ERROR = "(status IN ('failed', 'rejected')) = (error_kind IS NOT NULL)"
_NEW_ERROR = "(status IN ('failed', 'rejected', 'invalid')) = (error_kind IS NOT NULL)"


def _replace(status_check: str, error_check: str) -> None:
    op.drop_constraint(op.f("ck_model_usage_status_valid"), "model_usage", type_="check")
    op.drop_constraint(op.f("ck_model_usage_error_iff_failed"), "model_usage", type_="check")
    op.create_check_constraint(op.f("ck_model_usage_status_valid"), "model_usage", status_check)
    op.create_check_constraint(op.f("ck_model_usage_error_iff_failed"), "model_usage", error_check)


def upgrade() -> None:
    _replace(_NEW_STATUSES, _NEW_ERROR)


def downgrade() -> None:
    # The ledger is append-only, so invalid rows are never rewritten: while any exist, adding
    # the old status check fails and the downgrade stops instead of losing them.
    _replace(_OLD_STATUSES, _OLD_ERROR)
