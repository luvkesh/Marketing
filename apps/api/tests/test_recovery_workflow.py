"""The booking recovery sender as a Temporal workflow (``BookingRecovery``): per organization
with an active rule it runs one round in the connectors pool, which asks the Action Gateway
for one WhatsApp broadcast to the contacts whose follow-up is due, and later records what was
sent. Its schedule is checked in ``test_audit_verify`` with the other schedules."""

import os
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from temporalio import activity
from temporalio.client import Client
from temporalio.worker import Worker

from mos.core.config import Settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.activities import RecoveryActivities
from mos.orchestration.queues import task_queue
from mos.orchestration.types import DueOrganizations, RecoveryReport
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import RecoveryWorkflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_launch import budget
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop
from tests.test_publish_engine import TOKENS
from tests.test_recovery import ago, checkout, quiet_away
from tests.test_whatsapp_broadcasts import contact, opt_in, ready, until_done
from tests.test_whatsapp_templates import twin

pytestmark = [pytest.mark.integration, pytest.mark.temporal]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def look(client: Client, settings: Settings) -> RecoveryReport:
    return await client.execute_workflow(
        RecoveryWorkflow.run,
        id=f"booking-recovery-{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
        execution_timeout=timedelta(minutes=2),
    )


async def test_due_follow_ups_go_as_one_whatsapp_broadcast_and_are_recorded_once_sent(
    client: AsyncClient,
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> None:
    account, template = await ready(t, test_db, s3_store)
    await budget(t, test_db)
    await contact(t, "+919876500101", opt_in())
    await contact(t, "+919876500102", opt_in())  # started no booking
    step = {"delay_minutes": 60, "channel": "whatsapp", "template_id": template["id"]}
    await t.made("marketer", "PUT", "/recovery-rule", {"steps": [step], **quiet_away()})
    await t.made("marketer", "POST", "/recovery-rule/status", {"status": "active"})
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    started = checkout("CO-WA", None, ago(3))
    started["customer"] = {"phone": "+919876500101"}
    r = await shop.send(await shop.issue(), "checkouts", {"checkouts": [started]})
    assert r.status_code == 200, r.text
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checkout SET data_realm = 'demo' WHERE organization_id = :org"),
            {"org": t.org},
        )

    real = RecoveryActivities(test_db.app_maker)

    @activity.defn(name="recovery_due")
    async def due() -> DueOrganizations:
        found = await real.due()
        # Only this test's organization, so other tests' rules are left alone.
        found.org_ids = [o for o in found.org_ids if o == UUID(t.org)]
        return found

    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    async with (
        Worker(
            temporal_client,
            task_queue=task_queue(settings, "orchestration"),
            workflows=[RecoveryWorkflow],
            activities=[due],
        ),
        build_worker(temporal_client, settings, "connectors", deps),
    ):
        first = await look(temporal_client, settings)
        assert (first.organizations, first.rules, first.requested) == (1, 1, 1)
        [sent] = (await t.call("viewer", "GET", "/whatsapp-broadcasts")).json()
        assert (sent["status"], sent["recipient_count"]) == ("queued", 1)
        assert await until_done(t, test_db, s3_store, sent) == "sent"
        second = await look(temporal_client, settings)
        assert (second.requested, second.sent) == (0, 1)
    assert [m.to for m in twin().sent(account["account_ref"])] == ["919876500101"]
    [row] = (await t.call("viewer", "GET", "/checkouts")).json()
    shown = (await t.call("viewer", "GET", f"/checkouts/{row['id']}")).json()
    [message] = shown["messages"]
    assert (message["status"], message["whatsapp_broadcast_id"]) == ("sent", sent["id"])
