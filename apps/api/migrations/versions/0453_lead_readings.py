"""Daily readings of Lead Hunter's funnel for Results (``mos.measurement.lead_readings``).

Adds the data source kind ``first_party_leads``, one such source per brand and realm (a
partial unique index). The counts are taken by Lead Hunter's scheduled round, which already
runs per organization (migration 0451), so no new function is needed. Expand only.

Revision ID: 0453
Revises: 0441
"""

from alembic import op

revision = "0453"
down_revision = "0441"
branch_labels = None
depends_on = None

OLD = (
    "'manual', 'simulated', 'ga4', 'search_console', 'meta_insights', 'email_provider', "
    "'first_party_orders'"
)
NEW = OLD + ", 'first_party_leads'"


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
    op.create_index(
        "uq_data_source_leads_per_brand",
        "data_source",
        ["organization_id", "brand_id", "data_realm"],
        unique=True,
        postgresql_where="kind = 'first_party_leads'",
    )


def downgrade() -> None:
    op.drop_index("uq_data_source_leads_per_brand", table_name="data_source")
    # Rows of the new kind are kept: the old check holds for new rows only.
    _replace(OLD, not_valid=True)
