"""The ApprovalWait workflow (backlog 2.2.4): a signal, a recheck or the deadline ends the
wait, and Postgres holds the decision."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from temporalio.client import Client, WorkflowHandle

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import service
from mos.governance.models import Approval
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.types import ApprovalOutcome, ApprovalWaitRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ApprovalWaitWorkflow
from tests.conftest import DbHandles
from tests.helpers import first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org
from tests.test_approvals import approval_of, ask, decide

pytestmark = pytest.mark.temporal


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient, test_db: DbHandles) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    org = Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await service.set_autonomy(session, ctx, level=3, department="organic_social")
    return org


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def waiting(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> AsyncIterator[None]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    async with build_worker(temporal_client, settings, "orchestration", deps):
        yield


async def start(
    temporal_client: Client, settings: Settings, org: Org, approval_id: UUID, recheck: int = 900
) -> WorkflowHandle[ApprovalWaitWorkflow, ApprovalOutcome]:
    request = ApprovalWaitRequest(
        org_id=org.org_id, approval_id=approval_id, recheck_seconds=recheck
    )
    return await temporal_client.start_workflow(
        ApprovalWaitWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )


async def outcome(handle: WorkflowHandle[ApprovalWaitWorkflow, ApprovalOutcome]) -> str:
    result: ApprovalOutcome = await asyncio.wait_for(handle.result(), timeout=30)
    return result.status


@pytest.mark.usefixtures("waiting")
async def test_a_signal_ends_the_wait(
    temporal_client: Client, settings: Settings, test_db: DbHandles, org: Org
) -> None:
    row = await approval_of(test_db, org, await ask(test_db, org))
    handle = await start(temporal_client, settings, org, row.id)
    await decide(test_db, org, row.id, approve=True)
    await handle.signal(ApprovalWaitWorkflow.decided)
    assert await outcome(handle) == "approved"


@pytest.mark.usefixtures("waiting")
async def test_a_missed_signal_is_caught_at_the_next_recheck(
    temporal_client: Client, settings: Settings, test_db: DbHandles, org: Org
) -> None:
    row = await approval_of(test_db, org, await ask(test_db, org))
    handle = await start(temporal_client, settings, org, row.id, recheck=1)
    await asyncio.sleep(0.5)
    await decide(test_db, org, row.id, approve=False, comment="Not this week")
    assert await outcome(handle) == "rejected"
    # A wait started after the decision returns it at once.
    assert await outcome(await start(temporal_client, settings, org, row.id)) == "rejected"


@pytest.mark.usefixtures("waiting")
async def test_the_deadline_expires_the_approval(
    temporal_client: Client, settings: Settings, test_db: DbHandles, org: Org
) -> None:
    row = await approval_of(test_db, org, await ask(test_db, org))
    # 48 hours is too long for a test; only the database owner can move a deadline.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE approval SET expires_at = now() + interval '2 seconds' WHERE id = :i"),
            {"i": row.id},
        )
    handle = await start(temporal_client, settings, org, row.id)
    assert await outcome(handle) == "expired"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        stored = await session.get(Approval, row.id)
        assert stored is not None
        assert (stored.status, stored.decided_by) == ("expired", None)
        assert stored.decided_at is not None
        assert stored.decided_at >= stored.expires_at
        actions = await session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_id == row.id)
        )
        assert "governance.approval.expired" in actions.all()
