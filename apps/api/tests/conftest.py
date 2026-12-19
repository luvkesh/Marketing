"""Shared fixtures.

Unit tests need nothing. Tests marked ``integration`` get a fresh database
(``<configured db>_test``) migrated to head, accessed through the RLS-bound app role.
"""

import asyncio
import os
import socket
import sys
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from uuid import UUID

import boto3
import pytest
from alembic import command
from alembic.config import Config
from botocore.config import Config as BotoConfig
from moto.server import ThreadedMotoServer
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from mos.cli import _bootstrap
from mos.core.config import get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.iam.models import AppUser
from mos.tenancy.service import CreatedOrganization, create_organization
from tests.doubles import ScriptedScanner, SwitchableEmbedder


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config: pytest.Config) -> None:
    """Exit with pytest's own status once it has reported, skipping interpreter teardown.

    After every test passed, the integration run sometimes died with SIGSEGV (exit 139)
    in the interpreter's final garbage collection ("Garbage-collecting, <no Python
    frame>"): a native extension's object freed after its library was torn down. It
    happened on main too, and on a seemingly random subset of runs. Every test, fixture
    teardown and report has finished by now, so leaving here changes no result; it only
    stops that crash from turning a green run red.
    """
    status = getattr(config, "_mos_exitstatus", None)
    if status is None:
        return
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(int(status))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    session.config._mos_exitstatus = exitstatus  # type: ignore[attr-defined]


@dataclass
class DbHandles:
    owner_url: str
    app_url: str
    owner_engine: AsyncEngine
    app_engine: AsyncEngine
    app_maker: async_sessionmaker[AsyncSession]


async def _recreate_database(owner_url: str, db_name: str) -> None:
    admin = create_async_engine(
        make_url(owner_url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    async with admin.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    await admin.dispose()


@pytest.fixture(scope="session")
async def test_db() -> AsyncIterator[DbHandles]:
    settings = get_settings()
    base_owner = make_url(str(settings.migration_database_url))
    db_name = f"{base_owner.database}_test"
    owner_url = base_owner.set(database=db_name).render_as_string(hide_password=False)
    app_url = (
        make_url(str(settings.database_url))
        .set(database=db_name)
        .render_as_string(hide_password=False)
    )
    await _recreate_database(owner_url, db_name)

    cfg = Config("alembic.ini")
    cfg.attributes["url"] = owner_url
    await asyncio.to_thread(command.upgrade, cfg, "head")
    app_user = make_url(app_url)
    await _bootstrap(app_user.username or "mos_app_user", app_user.password or "mos_app", owner_url)

    owner_engine = create_async_engine(owner_url)
    app_engine = create_async_engine(app_url)
    yield DbHandles(
        owner_url,
        app_url,
        owner_engine,
        app_engine,
        async_sessionmaker(app_engine, expire_on_commit=False),
    )
    await app_engine.dispose()
    await owner_engine.dispose()


@pytest.fixture(scope="session")
async def relay_maker(test_db: DbHandles) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions as the outbox relay's login role (member of ``mos_relay``)."""
    relay_url = make_url(str(get_settings().relay_database_url)).set(
        database=make_url(test_db.app_url).database
    )
    await _bootstrap(
        relay_url.username or "mos_relay_user",
        relay_url.password or "mos_relay",
        test_db.owner_url,
        member_of="mos_relay",
    )
    engine = create_async_engine(relay_url.render_as_string(hide_password=False))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(scope="session")
async def purge_maker(test_db: DbHandles) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions as the organization purge's login role (member of ``mos_purge``)."""
    purge_url = make_url(str(get_settings().purge_database_url)).set(
        database=make_url(test_db.app_url).database
    )
    await _bootstrap(
        purge_url.username or "mos_purge_user",
        purge_url.password or "mos_purge",
        test_db.owner_url,
        member_of="mos_purge",
    )
    engine = create_async_engine(purge_url.render_as_string(hide_password=False))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(scope="session")
async def platform_maker(test_db: DbHandles) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions as the platform admin API's login role (member of ``mos_platform``)."""
    platform_url = make_url(str(get_settings().platform_database_url)).set(
        database=make_url(test_db.app_url).database
    )
    await _bootstrap(
        platform_url.username or "mos_platform_user",
        platform_url.password or "mos_platform",
        test_db.owner_url,
        member_of="mos_platform",
    )
    engine = create_async_engine(platform_url.render_as_string(hide_password=False))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(scope="session")
async def auditor_maker(test_db: DbHandles) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions as the audit chain check's login role (member of ``mos_auditor``)."""
    auditor_url = make_url(str(get_settings().auditor_database_url)).set(
        database=make_url(test_db.app_url).database
    )
    await _bootstrap(
        auditor_url.username or "mos_auditor_user",
        auditor_url.password or "mos_auditor",
        test_db.owner_url,
        member_of="mos_auditor",
    )
    engine = create_async_engine(auditor_url.render_as_string(hide_password=False))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def make_user(db: DbHandles, email: str) -> AppUser:
    async with db.app_maker() as session, session.begin():
        user = AppUser(
            id=uuid7(),
            oidc_issuer="https://test.invalid",
            oidc_subject=email,
            email=email,
            status="active",
        )
        session.add(user)
    return user


@dataclass
class TwoTenants:
    a: CreatedOrganization
    b: CreatedOrganization
    user_a: UUID
    user_b: UUID


@pytest.fixture
async def two_tenants(test_db: DbHandles) -> TwoTenants:
    suffix = uuid7().hex[-8:]
    ua = await make_user(test_db, f"a-{suffix}@example.test")
    ub = await make_user(test_db, f"b-{suffix}@example.test")
    a = await create_organization(
        owner_user_id=ua.id,
        name=f"Org A {suffix}",
        brand_name="Shared Name",
        maker=test_db.app_maker,
    )
    b = await create_organization(
        owner_user_id=ub.id,
        name=f"Org B {suffix}",
        brand_name="Shared Name",
        maker=test_db.app_maker,
    )
    return TwoTenants(a, b, ua.id, ub.id)


@pytest.fixture(scope="session")
def s3_store() -> Iterator[S3ObjectStore]:
    """A local fake S3 (moto server). It does not enforce presigned POST policies, which
    lets tests prove the API's own re-checks."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    client = boto3.client(
        "s3",
        region_name="ap-south-1",
        endpoint_url=f"http://127.0.0.1:{port}",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106 - local fake S3
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    store = S3ObjectStore(client, "mos-test")
    store.ensure_bucket()
    yield store
    server.stop()


@pytest.fixture
def scanner() -> ScriptedScanner:
    return ScriptedScanner()


@pytest.fixture
def embedder() -> SwitchableEmbedder:
    return SwitchableEmbedder()
