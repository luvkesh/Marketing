"""The scheduled audit chain check (backlog 1.2.6): the read-only ``mos_auditor`` role reads
every organization's audit events, a Temporal workflow checks each chain, a schedule starts
it, and ``mos.cli audit-verify`` runs the same check on demand.

The test database is shared, and other tests leave tampered chains behind, so these tests
only assert on organizations they created themselves."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio import activity
from temporalio.client import (
    Client,
    ScheduleActionStartWorkflow,
    ScheduleIntervalSpec,
    WorkflowFailureError,
)
from temporalio.exceptions import ActivityError, ApplicationError
from temporalio.worker import Worker

from mos.audit import service as audit
from mos.cli import _audit_verify
from mos.core.config import Settings, get_settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.schedules import ensure_schedules, schedule_id
from mos.orchestration.types import (
    AUDIT_RETENTION_SCHEDULE_ID,
    AUDIT_VERIFY_SCHEDULE_ID,
    LEAD_HUNTS_SCHEDULE_ID,
    ORDER_READINGS_SCHEDULE_ID,
    RECOVERY_SCHEDULE_ID,
    SCHEDULED_TASKS_SCHEDULE_ID,
    AuditVerifyReport,
)
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AuditChainVerifyWorkflow
from tests.conftest import DbHandles, TwoTenants

pytestmark = pytest.mark.integration

Maker = async_sessionmaker[AsyncSession]


@asynccontextmanager
async def tampered(test_db: DbHandles, org_id: UUID) -> AsyncIterator[None]:
    """Forges the organization's first audit event, and puts it back afterwards."""
    async with test_db.owner_engine.begin() as conn:  # schema owner (superuser locally/CI)
        original = (
            await conn.execute(
                text("SELECT data::text FROM audit_event WHERE organization_id = :o AND seq = 1"),
                {"o": org_id},
            )
        ).scalar_one()
        await conn.execute(
            text(
                'UPDATE audit_event SET data = \'{"name": "forged"}\' '
                "WHERE organization_id = :o AND seq = 1"
            ),
            {"o": org_id},
        )
    try:
        yield
    finally:
        async with test_db.owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE audit_event SET data = CAST(:d AS jsonb) "
                    "WHERE organization_id = :o AND seq = 1"
                ),
                {"o": org_id, "d": original},
            )


async def chains(auditor_maker: Maker) -> dict[UUID, audit.ChainReport]:
    async with auditor_maker() as session, session.begin():
        return {c.org_id: c.report for c in await audit.verify_all(session)}


async def test_every_organization_is_checked_and_a_forged_event_is_found(
    test_db: DbHandles, auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a.organization.id, two_tenants.b.organization.id
    async with tampered(test_db, b):
        reports = await chains(auditor_maker)
        assert reports[a].ok
        assert reports[a].events_checked == 3
        assert not reports[b].ok
        assert reports[b].first_broken_seq == 1
    # Put back, the chain verifies again.
    assert (await chains(auditor_maker))[b].ok


async def test_the_auditor_role_only_reads_organizations_and_audit_events(
    auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a.organization.id
    async with auditor_maker() as session:
        # Every organization, without an organization context.
        orgs = (await session.execute(text("SELECT id FROM organization"))).scalars().all()
        assert {a, two_tenants.b.organization.id} <= set(orgs)
    for statement in (
        "INSERT INTO audit_event (organization_id) VALUES (gen_random_uuid())",
        "UPDATE audit_event SET action = 'x'",
        "DELETE FROM audit_event",
        "UPDATE organization SET status = 'suspended'",
        "SELECT count(*) FROM brand",
        "SELECT count(*) FROM membership",
        "SELECT count(*) FROM app_user",
    ):
        async with auditor_maker() as session:
            with pytest.raises(DBAPIError, match="permission denied"):
                await session.execute(text(statement))


async def test_the_on_demand_command_reports_the_broken_organization(
    test_db: DbHandles, auditor_maker: Maker, two_tenants: TwoTenants
) -> None:
    del auditor_maker  # creates the login role
    url = make_url(str(get_settings().auditor_database_url)).set(
        database=make_url(test_db.app_url).database
    )
    b = two_tenants.b.organization.id
    async with tampered(test_db, b):
        intact, output = await _audit_verify(url.render_as_string(hide_password=False))
    report = json.loads(output)
    assert not intact
    assert {"org_id": str(b), "first_broken_seq": 1} in report["broken"]
    assert str(two_tenants.a.organization.id) not in {x["org_id"] for x in report["broken"]}
    assert report["organizations"] >= 2


# --- the workflow and its schedule -------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def dependencies(test_db: DbHandles, store: S3ObjectStore, auditor: Maker | None) -> Dependencies:
    return Dependencies(maker=test_db.app_maker, store=store, limiter=None, auditor_maker=auditor)


async def run_check(client: Client, settings: Settings) -> AuditVerifyReport:
    return await client.execute_workflow(
        AuditChainVerifyWorkflow.run,
        id=f"audit-verify-{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
        execution_timeout=timedelta(minutes=2),
    )


def failure(exc: WorkflowFailureError) -> ApplicationError:
    cause: BaseException | None = exc.cause
    if isinstance(cause, ActivityError):
        cause = cause.cause
    assert isinstance(cause, ApplicationError)
    return cause


@pytest.mark.temporal
async def test_the_workflow_fails_and_names_a_broken_chain(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    auditor_maker: Maker,
    two_tenants: TwoTenants,
) -> None:
    b = two_tenants.b.organization.id
    deps = dependencies(test_db, s3_store, auditor_maker)
    async with build_worker(temporal_client, settings, "orchestration", deps), tampered(test_db, b):
        with pytest.raises(WorkflowFailureError) as exc:
            await run_check(temporal_client, settings)
    error = failure(exc.value)
    assert error.type == "audit_chain_broken"
    (details,) = error.details
    broken = {x["org_id"]: x for x in details["broken"]}
    assert broken[str(b)]["first_broken_seq"] == 1
    assert str(two_tenants.a.organization.id) not in broken


@pytest.mark.temporal
async def test_without_the_auditor_role_the_check_refuses_at_once(
    temporal_client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    deps = dependencies(test_db, s3_store, None)
    async with build_worker(temporal_client, settings, "orchestration", deps):
        with pytest.raises(WorkflowFailureError) as exc:
            await run_check(temporal_client, settings)
    assert failure(exc.value).type == "auditor_setup"


@pytest.mark.temporal
@pytest.mark.parametrize(
    ("report", "passes"),
    [
        (AuditVerifyReport(organizations=2, events=7), True),
        (
            AuditVerifyReport.model_validate(
                {
                    "organizations": 2,
                    "events": 7,
                    "broken": [
                        {"org_id": str(uuid7()), "first_broken_seq": 4, "events_checked": 4}
                    ],
                }
            ),
            False,
        ),
    ],
)
async def test_the_workflow_passes_only_when_every_chain_holds(
    temporal_client: Client, settings: Settings, report: AuditVerifyReport, passes: bool
) -> None:
    """The workflow's own rule, against a stand-in activity (the shared test database always
    holds some other test's broken chain)."""

    @activity.defn(name="audit_verify_chains")
    async def verify() -> AuditVerifyReport:
        return report

    async with Worker(
        temporal_client,
        task_queue=task_queue(settings, "orchestration"),
        workflows=[AuditChainVerifyWorkflow],
        activities=[verify],
    ):
        if passes:
            assert await run_check(temporal_client, settings) == report
        else:
            with pytest.raises(WorkflowFailureError) as exc:
                await run_check(temporal_client, settings)
            assert failure(exc.value).type == "audit_chain_broken"


@pytest.mark.temporal
async def test_the_schedule_is_created_then_kept_up_to_date(
    temporal_client: Client, settings: Settings
) -> None:
    sid = schedule_id(settings, AUDIT_VERIFY_SCHEDULE_ID)
    retention = schedule_id(settings, AUDIT_RETENTION_SCHEDULE_ID)
    tasks = schedule_id(settings, SCHEDULED_TASKS_SCHEDULE_ID)
    recovery = schedule_id(settings, RECOVERY_SCHEDULE_ID)
    readings = schedule_id(settings, ORDER_READINGS_SCHEDULE_ID)
    hunts = schedule_id(settings, LEAD_HUNTS_SCHEDULE_ID)
    every = sorted([sid, retention, tasks, recovery, readings, hunts])
    handle = temporal_client.get_schedule_handle(sid)
    try:
        assert await ensure_schedules(temporal_client, settings) == every
        runner = (await temporal_client.get_schedule_handle(tasks).describe()).schedule
        assert runner.spec.intervals == [ScheduleIntervalSpec(every=timedelta(minutes=5))]
        assert isinstance(runner.action, ScheduleActionStartWorkflow)
        assert runner.action.workflow == "ScheduledTasks"
        assert runner.action.task_queue == task_queue(settings, "orchestration")
        sender = (await temporal_client.get_schedule_handle(recovery).describe()).schedule
        assert sender.spec.intervals == [ScheduleIntervalSpec(every=timedelta(minutes=15))]
        assert isinstance(sender.action, ScheduleActionStartWorkflow)
        assert sender.action.workflow == "BookingRecovery"
        assert sender.action.task_queue == task_queue(settings, "orchestration")
        orders = (await temporal_client.get_schedule_handle(readings).describe()).schedule
        assert orders.spec.intervals == [ScheduleIntervalSpec(every=timedelta(hours=3))]
        assert isinstance(orders.action, ScheduleActionStartWorkflow)
        assert orders.action.workflow == "OrderReadings"
        hunter = (await temporal_client.get_schedule_handle(hunts).describe()).schedule
        assert hunter.spec.intervals == [ScheduleIntervalSpec(every=timedelta(minutes=15))]
        assert isinstance(hunter.action, ScheduleActionStartWorkflow)
        assert hunter.action.workflow == "LeadHunts"
        daily = (await temporal_client.get_schedule_handle(retention).describe()).schedule
        assert daily.spec.intervals == [ScheduleIntervalSpec(every=timedelta(days=1))]
        assert isinstance(daily.action, ScheduleActionStartWorkflow)
        assert daily.action.workflow == "AuditRetention"
        assert daily.action.task_queue == task_queue(settings, "orchestration")
        first = await handle.describe()
        assert first.schedule.spec.intervals == [ScheduleIntervalSpec(every=timedelta(hours=24))]
        action = first.schedule.action
        assert isinstance(action, ScheduleActionStartWorkflow)
        assert action.workflow == "AuditChainVerify"
        assert action.task_queue == task_queue(settings, "orchestration")

        # Run again (every deploy does), with a new interval: updated, not duplicated.
        hourly = settings.model_copy(update={"audit_verify_interval_hours": 1})
        assert await ensure_schedules(temporal_client, hourly) == every
        second = await handle.describe()
        assert second.schedule.spec.intervals == [ScheduleIntervalSpec(every=timedelta(hours=1))]
        assert not second.schedule.state.paused

        # An operator paused one during an incident: the next deploy keeps it paused, with
        # their note, and still brings the rest of it up to date (t2-06).
        paused = temporal_client.get_schedule_handle(tasks)
        await paused.pause(note="operator paused during incident")
        slower = settings.model_copy(update={"scheduled_tasks_interval_minutes": 10})
        assert await ensure_schedules(temporal_client, slower) == every
        kept = (await paused.describe()).schedule
        assert (kept.state.paused, kept.state.note) == (True, "operator paused during incident")
        assert kept.spec.intervals == [ScheduleIntervalSpec(every=timedelta(minutes=10))]
        assert not (await handle.describe()).schedule.state.paused
    finally:
        await handle.delete()
        await temporal_client.get_schedule_handle(retention).delete()
        await temporal_client.get_schedule_handle(tasks).delete()
        await temporal_client.get_schedule_handle(recovery).delete()
        await temporal_client.get_schedule_handle(readings).delete()
        await temporal_client.get_schedule_handle(hunts).delete()
