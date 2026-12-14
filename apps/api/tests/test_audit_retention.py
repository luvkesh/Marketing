"""The end of a deleted organization's retention (DATABASE_SCHEMA.md §5, decided 2026-12-14):
ten years after the purge, its audit log, deletion requests and tombstone go too. The
database decides what is due, so the purge role cannot remove anything younger."""

import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.data_rights import deletion
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.types import RetentionReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AuditRetentionWorkflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_org_purge import busy_org, make_due, purge, schedule

pytestmark = pytest.mark.integration

Maker = async_sessionmaker[AsyncSession]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def purged_org(
    client: AsyncClient, test_db: DbHandles, store: S3ObjectStore, purge_maker: Maker
) -> dict[str, Any]:
    org = await busy_org(client, test_db, store)
    deletion_id = await schedule(client, org)
    await make_due(test_db, deletion_id)
    done = await purge(test_db, purge_maker, store, org["id"], deletion_id)
    assert done.status == "purged"
    return org


async def purged_ago(test_db: DbHandles, org_id: str, interval: str) -> None:
    # Only the database owner can move the date.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE org_deletion SET purged_at = now() - CAST(CAST(:ago AS text) AS interval) "
                "WHERE organization_id = :o AND status = 'purged'"
            ),
            {"ago": interval, "o": UUID(org_id)},
        )


async def kept(test_db: DbHandles, org_id: str) -> dict[str, int]:
    """What is left of the organization, read as the database owner (no RLS)."""
    async with test_db.owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT (SELECT count(*) FROM audit_event WHERE organization_id = :o) AS a, "
                    "(SELECT count(*) FROM org_deletion WHERE organization_id = :o) AS requests, "
                    "(SELECT count(*) FROM organization WHERE id = :o) AS org"
                ),
                {"o": UUID(org_id)},
            )
        ).one()
    return {"audit_event": row.a, "org_deletion": row.requests, "organization": row.org}


def ours(expired: list[deletion.Expired], *orgs: dict[str, Any]) -> dict[UUID, int]:
    # The shared test database may hold other tests' organizations.
    wanted = {UUID(o["id"]) for o in orgs}
    return {e.org_id: e.audit_events for e in expired if e.org_id in wanted}


async def test_ten_years_after_the_purge_the_kept_records_go(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, purge_maker: Maker
) -> None:
    old = await purged_org(client, test_db, s3_store, purge_maker)
    recent = await purged_org(client, test_db, s3_store, purge_maker)
    live = await busy_org(client, test_db, s3_store)
    await purged_ago(test_db, old["id"], "10 years 1 day")
    await purged_ago(test_db, recent["id"], "9 years 364 days")
    before = {o["id"]: await kept(test_db, o["id"]) for o in (old, recent, live)}
    assert before[old["id"]]["audit_event"] > 0
    assert before[old["id"]]["organization"] == 1

    expired = await deletion.expire_retention(purge_maker)
    assert ours(expired, old, recent, live) == {UUID(old["id"]): before[old["id"]]["audit_event"]}
    assert await kept(test_db, old["id"]) == {
        "audit_event": 0,
        "org_deletion": 0,
        "organization": 0,
    }
    # Not due yet, or never deleted: untouched.
    assert await kept(test_db, recent["id"]) == before[recent["id"]]
    assert await kept(test_db, live["id"]) == before[live["id"]]

    # Run again (the next day): nothing more to do.
    assert ours(await deletion.expire_retention(purge_maker), old, recent, live) == {}


async def test_the_purge_role_cannot_remove_a_younger_audit_log(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, purge_maker: Maker
) -> None:
    recent = await purged_org(client, test_db, s3_store, purge_maker)
    live = await busy_org(client, test_db, s3_store)
    await purged_ago(test_db, recent["id"], "9 years 364 days")
    before = {o["id"]: await kept(test_db, o["id"]) for o in (recent, live)}

    for org in (recent, live):
        ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
        async with tenant_session(ctx, purge_maker) as session:
            assert await session.scalar(text("SELECT mos_end_retention()")) is None
        # Directly: no rights on the kept tables at all.
        for statement in (
            "DELETE FROM audit_event",
            "DELETE FROM org_deletion",
            "DELETE FROM organization",
        ):
            with pytest.raises(DBAPIError, match="permission denied"):
                async with tenant_session(ctx, purge_maker) as session:
                    await session.execute(text(statement))
        assert await kept(test_db, org["id"]) == before[org["id"]]


async def test_only_the_purge_role_may_end_retention(test_db: DbHandles) -> None:
    for statement in ("SELECT mos_end_retention()", "SELECT mos_retention_expired_orgs()"):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with test_db.app_maker() as session, session.begin():
                await session.execute(text(statement))


async def test_ending_retention_needs_an_organization_in_the_session(purge_maker: Maker) -> None:
    with pytest.raises(DBAPIError, match="no organization in this session"):
        async with purge_maker() as session, session.begin():
            await session.execute(text("SELECT mos_end_retention()"))


# --- the workflow -------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
async def test_the_daily_workflow_ends_retention(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    purge_maker: Maker,
    temporal_client: Client,
    settings: Settings,
) -> None:
    old = await purged_org(client, test_db, s3_store, purge_maker)
    await purged_ago(test_db, old["id"], "10 years 1 day")
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, purge_maker=purge_maker
    )
    async with build_worker(temporal_client, settings, "orchestration", deps):
        report: RetentionReport = await temporal_client.execute_workflow(
            AuditRetentionWorkflow.run,
            id=f"audit-retention-{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
        )
    assert UUID(old["id"]) in report.organizations
    assert (await kept(test_db, old["id"]))["organization"] == 0
