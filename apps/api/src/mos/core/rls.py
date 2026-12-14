"""Helpers for row-level security in migrations. Every tenant table must use them."""

from alembic import op

APP_ROLE = "mos_app"


def enable_tenant_rls(table: str, column: str = "organization_id") -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING ({column} = mos_current_org()) WITH CHECK ({column} = mos_current_org())"
    )


def grant_dml(table: str, *, append_only: bool = False) -> None:
    privileges = "SELECT, INSERT" if append_only else "SELECT, INSERT, UPDATE, DELETE"
    op.execute(f"GRANT {privileges} ON {table} TO {APP_ROLE}")
