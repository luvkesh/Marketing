"""Helpers for row-level security in migrations. Every tenant table must use them."""

import re

from alembic import op

APP_ROLE = "mos_app"
# Purges deleted organizations' data (migration 0032): SELECT and DELETE on tenant tables.
PURGE_ROLE = "mos_purge"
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


def grant_dml(table: str, *, append_only: bool = False, delete: bool = True) -> None:
    """Grant the app role DML. ``append_only``: SELECT, INSERT. ``delete=False``: no DELETE
    (rows are released or superseded, never removed)."""
    if append_only:
        privileges = "SELECT, INSERT"
    elif not delete:
        privileges = "SELECT, INSERT, UPDATE"
    else:
        privileges = "SELECT, INSERT, UPDATE, DELETE"
    op.execute(f"GRANT {privileges} ON {ident(table)} TO {APP_ROLE}")  # nosemgrep


def grant_read(table: str) -> None:
    """Platform tables the app may read but never change (e.g. the global pause)."""
    op.execute(f"GRANT SELECT ON {ident(table)} TO {APP_ROLE}")  # nosemgrep


def grant_purge(table: str) -> None:
    """Let the purge role delete the table's rows (RLS still scopes it to one organization).
    Every tenant table needs it, except the audit log and ``org_deletion``, which are kept."""
    op.execute(f"GRANT SELECT, DELETE ON {ident(table)} TO {PURGE_ROLE}")  # nosemgrep
