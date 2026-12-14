"""db-bootstrap passes the role name and password to Postgres as bound values, so
passwords with quotes or dollar signs cannot break out of the statement."""

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from mos.cli import _bootstrap
from mos.core.config import get_settings
from mos.core.rls import ident

ODD_PASSWORD = "it's $$ \"odd\" '); DROP ROLE mos_app; --"  # noqa: S105 (test value)


@pytest.mark.parametrize("name", ["organization", "audit_event", "_x1"])
def test_ident_accepts_plain_identifiers(name: str) -> None:
    assert ident(name) == name


@pytest.mark.parametrize("name", ["", "Brand", "brand;drop", "a b", "1table", "x" * 64, 'b"x'])
def test_ident_rejects_anything_else(name: str) -> None:
    with pytest.raises(ValueError, match="not a plain SQL identifier"):
        ident(name)


async def test_bootstrap_refuses_odd_role_names() -> None:
    with pytest.raises(SystemExit):
        await _bootstrap("mos; DROP ROLE mos_app", "pw", "postgresql+asyncpg://unused/unused")


@pytest.mark.integration
async def test_bootstrap_creates_then_updates_a_login_role() -> None:
    owner_url = str(get_settings().migration_database_url)
    role = "mos_bootstrap_test"
    owner = create_async_engine(owner_url)
    try:
        await _bootstrap(role, "first-password", owner_url)
        await _bootstrap(role, ODD_PASSWORD, owner_url)  # second run updates the password
        base = make_url(owner_url)
        login = URL.create(
            base.drivername,
            username=role,
            password=ODD_PASSWORD,
            host=base.host,
            port=base.port,
            database=base.database,
        )
        engine = create_async_engine(login)
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar() == role
            member = text("SELECT pg_has_role(current_user, 'mos_app', 'MEMBER')")
            assert (await conn.execute(member)).scalar() is True
        await engine.dispose()
        async with owner.connect() as conn:
            app_role = text("SELECT 1 FROM pg_roles WHERE rolname = 'mos_app'")
            assert (await conn.execute(app_role)).first(), "the shared app role survives"
    finally:
        async with owner.begin() as conn:
            await conn.execute(text("DROP ROLE IF EXISTS mos_bootstrap_test"))
        await owner.dispose()
