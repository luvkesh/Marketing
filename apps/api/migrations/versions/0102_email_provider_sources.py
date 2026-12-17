"""email provider sources

A data source of kind ``email_provider``: what a real email provider's account fills
(Amazon SES events, backlog 6.5.5). Simulated email accounts stay ``simulated``.

Revision ID: 0102
Revises: 0101
"""

from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

OLD = "'manual', 'simulated', 'ga4', 'search_console', 'meta_insights'"
NEW = OLD + ", 'email_provider'"


def _replace(kinds: str, *, not_valid: bool = False) -> None:
    op.drop_constraint(op.f("ck_data_source_kind_valid"), "data_source", type_="check")
    op.create_check_constraint(
        op.f("ck_data_source_kind_valid"),
        "data_source",
        f"kind IN ({kinds})",
        postgresql_not_valid=not_valid,
    )


def upgrade() -> None:
    _replace(NEW)


def downgrade() -> None:
    # Rows of the new kind are kept: the old check holds for new rows only.
    _replace(OLD, not_valid=True)
