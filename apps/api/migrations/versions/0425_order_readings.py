"""Daily readings of the brand's own orders for Results (``mos.measurement.orders``).

Adds the data source kind ``first_party_orders``, one such source per brand and realm (a
partial unique index), and ``mos_order_reading_orgs``: the organizations with orders in the
last 91 days, for the ``OrderReadings`` job. It runs as its owner (the role running
migrations) and returns organization ids only; row security binds the owner too (FORCE), so
the owner gets a read policy of its own on ``customer_order``, as in migration 0134. Expand
only.

Revision ID: 0425
Revises: 0410
"""

from alembic import op

from mos.core.rls import APP_ROLE

revision = "0425"
down_revision = "0410"
branch_labels = None
depends_on = None

OLD = "'manual', 'simulated', 'ga4', 'search_console', 'meta_insights', 'email_provider'"
NEW = OLD + ", 'first_party_orders'"

ORGS = "mos_order_reading_orgs(integer)"
ORGS_SQL = """
CREATE FUNCTION mos_order_reading_orgs(max_orgs integer) RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT organization_id FROM public.customer_order
    WHERE ordered_at >= now() - interval '91 days'
    GROUP BY organization_id
    ORDER BY organization_id
    LIMIT greatest(max_orgs, 0)
$$
"""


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
        "uq_data_source_orders_per_brand",
        "data_source",
        ["organization_id", "brand_id", "data_realm"],
        unique=True,
        postgresql_where="kind = 'first_party_orders'",
    )
    op.execute(
        "CREATE POLICY order_readings_owner ON customer_order FOR SELECT TO CURRENT_USER "
        "USING (true)"
    )
    op.execute(ORGS_SQL)
    op.execute(f"REVOKE ALL ON FUNCTION {ORGS} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ORGS} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ORGS}")
    op.execute("DROP POLICY order_readings_owner ON customer_order")
    op.drop_index("uq_data_source_orders_per_brand", table_name="data_source")
    # Rows of the new kind are kept: the old check holds for new rows only.
    _replace(OLD, not_valid=True)
