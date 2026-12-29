"""Waking task graphs again (follow-up to backlog 2.2.3 and 2.2.6): a graph claims its run,
events about the run name the graph, and the outbox relay wakes it after a review, a new
task or a resume. Runs another workflow drives are never woken."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.orchestration import client as temporal
from mos.orchestration import task_graph
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay, graph_to_wake
from mos.orchestration.types import GraphReport, GraphRequest
from mos.orchestration.workflows import TaskGraphWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.workflow import service as workflow
from mos.workflow.models import WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_agent_runtime import NARRATIVE
from tests.test_agent_tasks import load, system, workers
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done
from tests.test_outbox_relay import drain
from tests.test_task_graph import graph, move, step

ORG, RUN = uuid4(), uuid4()
DRIVER = task_graph.graph_id(RUN)


def event(kind: str, entity_id: UUID = RUN, /, **data: Any) -> OutboxEvent:
    return OutboxEvent(
        organization_id=ORG, event_type=kind, entity_id=entity_id, data=data, entity_type="x"
    )


def task_event(kind: str, **data: Any) -> OutboxEvent:
    return event(kind, uuid4(), workflow_instance_id=str(RUN), **data)


# --- which events wake a graph -------------------------------------------------------------


def test_the_graph_id_is_the_requests_workflow_id() -> None:
    assert GraphRequest(org_id=ORG, instance_id=RUN).workflow_id == DRIVER


@pytest.mark.parametrize(
    ("found", "wakes"),
    [
        (task_event("task.state_changed", to="approved", driver=DRIVER), True),
        (task_event("task.state_changed", to="completed", driver=DRIVER), True),
        (task_event("task.state_changed", to="rejected", driver=DRIVER), True),
        (task_event("task.state_changed", to="cancelled", driver=DRIVER), True),
        (task_event("task.created", state="draft", driver=DRIVER), True),
        (
            event("workflow.state_changed", **{"from": "paused", "to": "assigned"}, driver=DRIVER),
            True,
        ),
        (
            event("workflow.state_changed", **{"from": "blocked", "to": "draft"}, driver=DRIVER),
            True,
        ),
        # The graph's own progress, holds and endings wake nothing.
        (task_event("task.state_changed", to="qa_review", driver=DRIVER), False),
        (task_event("task.state_changed", to="in_progress", driver=DRIVER), False),
        (
            event("workflow.state_changed", **{"from": "assigned", "to": "paused"}, driver=DRIVER),
            False,
        ),
        (
            event("workflow.state_changed", **{"from": "paused", "to": "cancelled"}, driver=DRIVER),
            False,
        ),
        (
            event("workflow.state_changed", **{"from": "draft", "to": "planned"}, driver=DRIVER),
            False,
        ),
        # Runs no graph claimed, or another workflow drives.
        (task_event("task.state_changed", to="approved"), False),
        (task_event("task.state_changed", to="approved", driver="weekly-review:x"), False),
        (
            task_event("task.state_changed", to="approved", driver=task_graph.graph_id(uuid4())),
            False,
        ),
        (
            event("task.state_changed", to="approved", driver=DRIVER, workflow_instance_id="x"),
            False,
        ),
        (event("governance.approval.decided", driver=DRIVER), False),
    ],
)
def test_only_events_that_can_let_more_run_wake_the_graph_that_drives_the_run(
    found: OutboxEvent, wakes: bool
) -> None:
    request = graph_to_wake(found)
    assert (request is not None) == wakes
    if request is not None:
        assert (request.org_id, request.instance_id) == (ORG, RUN)
        assert request.workflow_id == DRIVER


# --- claiming ------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def instance_of(test_db: DbHandles, org: Org, instance_id: UUID) -> WorkflowInstance:
    async with tenant_session(system(org), test_db.app_maker) as session:
        found = await session.get(WorkflowInstance, instance_id)
        assert found is not None
        return found


async def outbox(test_db: DbHandles, org: Org, entity_id: UUID) -> list[OutboxEvent]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        return list(
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.entity_id == entity_id)
                .order_by(OutboxEvent.id)
            )
        )


async def claimed_step(test_db: DbHandles, org: Org, instance_id: UUID) -> task_graph.Step:
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await task_graph.step(session, ctx, instance_id, claim=True)


@pytest.mark.integration
async def test_a_graph_claims_its_run_and_events_then_name_it(test_db: DbHandles, org: Org) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "b": ("a",)})
    # Reading without claiming changes nothing.
    await step(test_db, org, instance_id)
    assert (await instance_of(test_db, org, instance_id)).temporal_workflow_id is None
    assert "driver" not in (await outbox(test_db, org, t["a"]))[-1].data

    first = await claimed_step(test_db, org, instance_id)
    assert first.ready == [t["a"]]
    driver = task_graph.graph_id(instance_id)
    assert (await instance_of(test_db, org, instance_id)).temporal_workflow_id == driver
    await move(test_db, org, t["a"], "in_progress", "qa_review", "approved")
    approved = (await outbox(test_db, org, t["a"]))[-1]
    assert approved.data == {
        "from": "qa_review",
        "to": "approved",
        "workflow_instance_id": str(instance_id),
        "driver": driver,
    }
    assert graph_to_wake(approved) == GraphRequest(org_id=org.org_id, instance_id=instance_id)
    # Claiming again changes nothing, and the claim is audited once.
    await claimed_step(test_db, org, instance_id)
    async with tenant_session(system(org), test_db.app_maker) as session:
        claims = list(
            await session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.entity_id == instance_id,
                    AuditEvent.action == "workflow.driver_claimed",
                )
                .order_by(AuditEvent.seq)
            )
        )
    assert [c.data for c in claims] == [{"driver": driver}]


@pytest.mark.integration
async def test_a_graph_leaves_a_run_another_workflow_drives_alone(
    test_db: DbHandles, org: Org
) -> None:
    instance_id, t = await graph(test_db, org, {"a": ()})
    async with tenant_session(system(org), test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, instance_id)
        assert instance is not None
        instance.temporal_workflow_id = f"weekly-review:{uuid7()}"
    result = await claimed_step(test_db, org, instance_id)
    assert (result.halted, result.ready) == (task_graph.DRIVEN_ELSEWHERE, [])
    assert (await load(test_db, org, t["a"])).state == "draft"


# --- the relay wakes the graph (Temporal) --------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def until(check: Callable[[], Awaitable[bool]], seconds: float = 30) -> None:
    for _ in range(int(seconds * 10)):
        if await check():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


@pytest.mark.temporal
async def test_a_resumed_or_reviewed_run_carries_on_without_anyone_restarting_it(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    instance_id, t = await graph(test_db, org, {"a": (), "b": ("a",)})
    owner = org.ctx()
    async with tenant_session(owner, test_db.app_maker) as session:
        paused = await session.get(WorkflowInstance, instance_id)
        assert paused is not None
        await workflow.pause_run(session, owner, paused, "Brand review this week")

    provider = Scripted(done(NARRATIVE), done(NARRATIVE))
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    svc = AgentServices(gateway, LocalHashingEmbedder())
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, svc)
    redis = Redis.from_url(str(get_settings().redis_url))
    queue = task_queue(settings, "orchestration")
    relay = Relay(redis, temporal_client, queue, maxlen=100)
    request = GraphRequest(org_id=org.org_id, instance_id=instance_id)

    async def state(key: str) -> str:
        return (await load(test_db, org, t[key])).state

    try:
        async with orchestration, agents:
            # A paused run: the graph claims it and stops at once.
            first: GraphReport = await temporal_client.execute_workflow(
                TaskGraphWorkflow.run, request, id=request.workflow_id, task_queue=queue
            )
            assert (first.halted, first.ran) == ("workflow_paused", [])
            await relay_batch(relay_maker, relay.deliver)

            # Resumed: the relay starts the graph again and the first task runs.
            async with tenant_session(owner, test_db.app_maker) as session:
                held = await session.get(WorkflowInstance, instance_id)
                assert held is not None
                await workflow.resume_run(session, owner, held, None)
            await relay_batch(relay_maker, relay.deliver)

            async def a_ran() -> bool:
                return await state("a") == "qa_review"

            await until(a_ran)
            assert await state("b") == "draft"

            # Reviewed: approving the first task lets the second run.
            await move(test_db, org, t["a"], "approved")

            async def b_ran() -> bool:
                await relay_batch(relay_maker, relay.deliver)
                return await state("b") == "qa_review"

            await until(b_ran)
            assert len(provider.calls) == 2
    finally:
        await redis.delete(stream_key(org.org_id))
        await redis.aclose()


# --- which workflow a decided approval wakes -----------------------------------------------


def test_a_decided_approval_wakes_the_reply_or_broadcast_that_waits_on_it() -> None:
    from mos.orchestration.relay import waiting_on_approval
    from mos.orchestration.types import (
        PUBLICATION_CHANGED,
        REPLY_CHANGED,
        REVIEW_REPLY_CHANGED,
        WHATSAPP_BROADCAST_CHANGED,
    )

    reply, broadcast = uuid4(), uuid4()
    decided = "governance.approval.decided"

    def told(action: str, **refs: str) -> tuple[str, str] | None:
        return waiting_on_approval(event(decided, uuid4(), action_type=action, refs=refs))

    assert told("whatsapp.reply", reply_id=str(reply)) == (f"reply:{reply}", REPLY_CHANGED)
    assert told("community.reply", reply_id=str(reply)) == (f"reply:{reply}", REPLY_CHANGED)
    assert told("community.message_reply", reply_id=str(reply)) == (
        f"reply:{reply}",
        REPLY_CHANGED,
    )
    assert told("community.review_reply", reply_id=str(reply)) == (
        f"review-reply:{reply}",
        REVIEW_REPLY_CHANGED,
    )
    assert told("whatsapp.broadcast", whatsapp_broadcast_id=str(broadcast)) == (
        f"whatsapp-broadcast:{broadcast}",
        WHATSAPP_BROADCAST_CHANGED,
    )
    # Anything else, an old event without refs, or a bad id: only ApprovalWait is told.
    # A post waiting on its approval reads the decision at once too.
    assert told("content.publish", publication_id=str(reply)) == (
        f"publish:{reply}",
        PUBLICATION_CHANGED,
    )
    assert told("content.publish") is None
    assert told("whatsapp.reply", reply_id="not-a-uuid") is None
    assert waiting_on_approval(event(decided, uuid4(), status="approved")) is None
