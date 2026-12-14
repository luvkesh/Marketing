"""Operational commands: ``python -m mos.cli <command>``.

``db-bootstrap`` creates the application login role (member of ``mos_app``) for local
and CI databases. In AWS the role is created by infrastructure code with a secret
from Secrets Manager.
"""

import argparse
import asyncio
import os
import subprocess
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from mos.core.config import get_settings


async def _bootstrap(app_user: str, password: str, owner_url: str | None = None) -> None:
    if not app_user.replace("_", "").isalnum():
        raise SystemExit("invalid role name")
    engine = create_async_engine(owner_url or str(get_settings().migration_database_url))
    async with engine.begin() as conn:
        exists = (
            await conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": app_user})
        ).first()
        quoted_pw = password.replace("'", "''")
        verb = "ALTER" if exists else "CREATE"
        await conn.execute(text(f"{verb} ROLE {app_user} LOGIN PASSWORD '{quoted_pw}'"))
        await conn.execute(text(f"GRANT mos_app TO {app_user}"))
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="mos")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="alembic upgrade head")
    boot = sub.add_parser("db-bootstrap", help="create the app login role (local/CI)")
    boot.add_argument("--app-user", default="mos_app_user")
    boot.add_argument("--password-env", default="MOS_APP_DB_PASSWORD")
    args = parser.parse_args()

    if args.command == "migrate":
        sys.exit(subprocess.call(["alembic", "upgrade", "head"]))  # noqa: S607
    if args.command == "db-bootstrap":
        if get_settings().environment not in ("local", "ci"):
            raise SystemExit("db-bootstrap is for local/ci; use infrastructure code elsewhere")
        asyncio.run(_bootstrap(args.app_user, os.environ.get(args.password_env, "mos_app")))


if __name__ == "__main__":
    main()
