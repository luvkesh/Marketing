"""Helpers for row-level security in migrations. Every tenant table must use them."""

import re

from alembic import op

APP_ROLE = "mos_app"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def ident(name: str) -> str:
    """DDL cannot take bound parameters, so identifiers are checked before use."""
    if not _IDENT.fullmatch(name):
        raise ValueError(f"not a plain SQL identifier: {name!r}")
    return name


def enable_tenant_rls(table: str, column: str = "organization_id") -> None:
    # DDL takes no bind parameters; identifiers are validated by ident() (nosemgrep below).
    table, column = ident(table), ident(column)
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")  # nosemgrep
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")  # nosemgrep
    op.execute(  # nosemgrep
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING ({column} = mos_current_org()) WITH CHECK ({column} = mos_current_org())"
    )


def grant_dml(table: str, *, append_only: bool = False) -> None:
    privileges = "SELECT, INSERT" if append_only else "SELECT, INSERT, UPDATE, DELETE"
    op.execute(f"GRANT {privileges} ON {ident(table)} TO {APP_ROLE}")  # nosemgrep
