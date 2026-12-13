"""db-bootstrap passes the role name and password to Postgres as bound values, so
passwords with quotes or dollar signs cannot break out of the statement."""

import sys

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from mos.cli import _bootstrap, main
from mos.core.config import Settings, get_settings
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


@pytest.mark.parametrize("group", ["pg_write_server_files", "mos", "mos_app; DROP"])
async def test_bootstrap_grants_only_the_app_and_relay_groups(group: str) -> None:
    with pytest.raises(SystemExit, match="invalid group role"):
        await _bootstrap("mos_x", "pw", "postgresql+asyncpg://unused/unused", member_of=group)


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


def test_hosted_settings_reach_s3_with_the_task_role() -> None:
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("t" * 40),
    )
    assert hosted.s3_endpoint_url is None
    assert hosted.s3_access_key_id is None
    assert hosted.s3_secret_access_key is None
    local = Settings(environment="local")
    assert local.s3_endpoint_url == "http://localhost:9000"
    explicit = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("t" * 40),
        s3_endpoint_url="https://s3.example.test",
    )
    assert explicit.s3_endpoint_url == "https://s3.example.test"


@pytest.mark.parametrize(
    ("argv", "variable"),
    [
        (["db-bootstrap"], "MOS_APP_DB_PASSWORD"),
        (["db-bootstrap", "--role", "relay"], "MOS_RELAY_DB_PASSWORD"),
        (["db-bootstrap", "--role", "purge"], "MOS_PURGE_DB_PASSWORD"),
        (["db-bootstrap", "--role", "platform"], "MOS_PLATFORM_DB_PASSWORD"),
        (["db-bootstrap", "--role", "auditor"], "MOS_AUDITOR_DB_PASSWORD"),
    ],
)
def test_hosted_bootstrap_needs_a_real_password(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], variable: str
) -> None:
    monkeypatch.setenv("MOS_ENVIRONMENT", "staging")
    monkeypatch.setenv("MOS_AV_SCANNER", "clamd")
    monkeypatch.setenv("MOS_EMBEDDING_PROVIDER", "bedrock_cohere")
    monkeypatch.setenv("MOS_EXECUTION_TOKEN_SECRET", "t" * 40)
    monkeypatch.setenv("MOS_APP_DB_PASSWORD", "short")
    monkeypatch.setenv("MOS_RELAY_DB_PASSWORD", "short")
    monkeypatch.setenv("MOS_PURGE_DB_PASSWORD", "short")
    monkeypatch.setenv("MOS_PLATFORM_DB_PASSWORD", "short")
    monkeypatch.setattr(sys, "argv", ["mos", *argv])
    get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit, match=f"{variable} must hold a password of 24\\+"):
            main()
    finally:
        get_settings.cache_clear()
