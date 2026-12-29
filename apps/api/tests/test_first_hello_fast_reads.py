"""First Hello needs a comment before it can answer it: while a brand has it on, the
AccountSync workflow reads comments every couple of minutes between its scheduled rounds,
over yesterday and today, so a new comment waits minutes rather than the 6 to 12 hours of a
round (and a round reads only complete days). With First Hello off, nothing changes."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from temporalio.client import Client

from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.models import SyncRun
from mos.orchestration import client as temporal
from mos.orchestration.activities import AccountSyncActivities
from mos.orchestration.queues import task_queue
from mos.orchestration.types import AccountSyncReport, AccountSyncRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AccountSyncWorkflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_account_sync import eventually
from tests.test_calendar import Team, team
from tests.test_publications import connect


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def request_for(t: Team, account: dict[str, object], **extra: int) -> AccountSyncRequest:
    return AccountSyncRequest(
        org_id=UUID(t.org), brand_id=UUID(t.brand), account_id=UUID(str(account["id"])), **extra
    )


@pytest.mark.integration
async def test_comments_are_planned_fast_only_while_first_hello_is_on(
    t: Team, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_instagram", "ig-fast-plan")
    plan = AccountSyncActivities(test_db.app_maker).plan
    off = await plan(request_for(t, account))
    assert (off.fast_resources, off.interval_seconds) == ([], 6 * 3600)
    r = await t.call("owner", "PUT", "/first-hello/comments", {"enabled": True})
    assert r.status_code == 200, r.text
    on = await plan(request_for(t, account))
    assert on.fast_resources == ["post_comments", "messages"]
    assert on.fast_interval_seconds == get_settings().first_hello_read_seconds == 120
    # A test may read faster; a round still reads its usual resources and days.
    quick = await plan(request_for(t, account, fast_interval_seconds=1))
    assert quick.fast_interval_seconds == 1
    assert quick.resources == on.resources == off.resources
    # An account with nothing to read fast is not changed by First Hello.
    site = await connect(t, "simulated_analytics", "site-fast-plan")
    assert (await plan(request_for(t, site))).fast_resources == []


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def workers(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> AsyncIterator[None]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    async with (
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_while_first_hello_is_on_comments_are_read_between_rounds(
    t: Team, temporal_client: Client, settings: Settings, test_db: DbHandles
) -> None:
    account = await connect(t, "simulated_instagram", f"ig-fast-{uuid7().hex[-8:]}")
    r = await t.call("owner", "PUT", "/first-hello/comments", {"enabled": True})
    assert r.status_code == 200, r.text
    request = request_for(t, account, fast_interval_seconds=1)
    handle = await temporal_client.start_workflow(
        AccountSyncWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )
    today = datetime.now(UTC).date()
    ctx = OrgContext(UUID(t.org), "system", None)

    async def read_today() -> bool:
        async with tenant_session(ctx, test_db.app_maker) as session:
            found = await session.scalar(
                select(func.count())
                .select_from(SyncRun)
                .where(
                    SyncRun.data_source_id == UUID(str(account["data_source_id"])),
                    SyncRun.window_end == today,
                )
            )
        return (found or 0) >= 1

    # Today's comments are read within seconds, though the next round is 6 hours away. The
    # same comments read again keep the same sync run (same content), so the reads are
    # counted from the run's report.
    await eventually(read_today)
    await asyncio.sleep(3)
    r = await t.call("owner", "POST", f"/integrations/{account['id']}/revoke", {})
    assert r.status_code == 200, r.text
    await handle.signal("account_changed")
    report: AccountSyncReport = await asyncio.wait_for(handle.result(), timeout=30)
    assert report.ended == "revoked"
    assert report.rounds == 1
    assert report.fast_reads >= 2
