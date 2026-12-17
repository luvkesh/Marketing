"""The scheduled task runner as a Temporal workflow (``ScheduledTasks``): it claims and runs
each due task once, as the person who made it; a run whose step keeps failing is recorded
as failed. Its schedule is checked in ``test_audit_verify`` with the other schedules."""

import os
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from temporalio import activity
from temporalio.client import Client
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.activities import ScheduledTaskActivities
from mos.orchestration.queues import task_queue
from mos.orchestration.types import DueOrganizations, ScheduledRunReport, ScheduledTasksReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ScheduledTasksWorkflow
from mos.scheduled_tasks import api as scheduled
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_research import brand as new_brand
from tests.test_scheduled_tasks import WEEKLY_REPORT, create, due_since, system

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def look(client: Client, settings: Settings) -> ScheduledTasksReport:
    return await client.execute_workflow(
        ScheduledTasksWorkflow.run,
        id=f"scheduled-tasks-{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
        execution_timeout=timedelta(minutes=2),
    )


@pytest.mark.temporal
async def test_the_workflow_runs_a_due_task_once(
    client: AsyncClient,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    b = await new_brand(client)
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    await due_since(test_db, task["id"], 10)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    async with build_worker(temporal_client, settings, "orchestration", deps):
        first = await look(temporal_client, settings)
        second = await look(temporal_client, settings)
    # The shared test database may hold other tests' due tasks; this one ran once.
    assert first.organizations >= 1
    assert first.succeeded >= 1
    async with tenant_session(system(b), test_db.app_maker) as s:
        (run,) = await scheduled.runs_of(s, UUID(task["id"]))
        assert (run.status, run.trigger, run.result_ref_type) == (
            "succeeded",
            "schedule",
            "results_report",
        )
        (report,) = await scheduled.list_reports(s, UUID(b["brand"]))
        assert report.run_id == run.id
    # The second look found nothing more to run for it (asserted above: one run).
    assert second.runs <= first.runs


@pytest.mark.temporal
async def test_a_run_that_keeps_failing_is_recorded_as_failed(
    client: AsyncClient, temporal_client: Client, settings: Settings, test_db: DbHandles
) -> None:
    b = await new_brand(client)
    task = await create(client, b, b["owner"], WEEKLY_REPORT)
    await due_since(test_db, task["id"], 10)
    real = ScheduledTaskActivities(test_db.app_maker)

    @activity.defn(name="scheduled_tasks_due")
    async def due() -> DueOrganizations:
        found = await real.due()
        # Only this test's organization, so other tests' tasks are left alone.
        found.org_ids = [o for o in found.org_ids if o == UUID(b["org"])]
        return found

    @activity.defn(name="scheduled_task_run")
    async def broken(org_id: UUID, run_id: UUID) -> ScheduledRunReport:
        raise ApplicationError("database gone", non_retryable=True)

    async with Worker(
        temporal_client,
        task_queue=task_queue(settings, "orchestration"),
        workflows=[ScheduledTasksWorkflow],
        activities=[due, real.claim, broken, real.fail],
    ):
        report = await look(temporal_client, settings)
    assert (report.organizations, report.runs, report.failed) == (1, 1, 1)
    async with tenant_session(system(b), test_db.app_maker) as s:
        (run,) = await scheduled.runs_of(s, UUID(task["id"]))
    assert (run.status, run.reason_code, run.reason) == (
        "failed",
        "run_error",
        "The run failed unexpectedly. The task runs again at its next time.",
    )
