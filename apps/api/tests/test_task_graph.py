"""The task graph scheduler (backlog 2.2.3) and its spend guard (2.2.5): ready tasks run in
parallel up to a limit, dependencies wait for approved work, failures cancel what depends
on them, and a runaway graph halts and escalates to a person."""

import asyncio
import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, task_graph
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.types import GraphReport, GraphRequest
from mos.orchestration.workflows import TaskGraphWorkflow
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_agent_runtime import NARRATIVE, REQUEST
from tests.test_agent_tasks import load, run, services, system, workers
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done

REVIEWER = UUID(int=43)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


async def graph(
    test_db: DbHandles, org: Org, edges: dict[str, tuple[str, ...]]
) -> tuple[UUID, dict[str, UUID]]:
    """An instance with one data-analyst task per key, depending on the keys given."""
    ctx = system(org)
    ids: dict[str, UUID] = {}
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await workflow.create_instance(
            session,
            ctx,
            brand_id=org.brand_id,
            definition_key="analysis",
            definition_version=1,
            trigger_type="manual",
        )
        for key, needs in edges.items():
            task = await agent_tasks.add_agent_task(
                session,
                ctx,
                instance,
                key=key,
                agent_key="d10.data_analyst",
                payload=REQUEST,
                depends_on=tuple(ids[n] for n in needs),
            )
            ids[key] = task.id
        return instance.id, ids


async def step(
    test_db: DbHandles,
    org: Org,
    instance_id: UUID,
    limit: int = task_graph.DEFAULT_SPEND_LIMIT_NANOS,
) -> task_graph.Step:
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await task_graph.step(session, ctx, instance_id, spend_limit_nanos=limit)


async def move(
    test_db: DbHandles, org: Org, task_id: UUID, *targets: str, reason: str = ""
) -> None:
    ctx = OrgContext(org_id=org.org_id, actor_type="agent", actor_id=REVIEWER)
    async with tenant_session(ctx, test_db.app_maker) as session:
        task = await session.get(Task, task_id)
        assert task is not None
        for target in targets:
            await workflow.transition(
                session, ctx, task, target, workflow.Evidence(reason=reason or None)
            )


@pytest.mark.integration
async def test_tasks_wait_for_approved_dependencies(test_db: DbHandles, org: Org) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "d": (), "b": ("a",), "c": ("b",)})
    first = await step(test_db, org, instance_id)
    assert (first.ready, first.waiting, first.halted) == ([t["a"], t["d"]], 2, None)
    assert (await load(test_db, org, t["a"])).state == "assigned"
    # Reading the graph again changes nothing.
    assert (await step(test_db, org, instance_id)).ready == [t["a"], t["d"]]

    # Output waiting for review is not enough; approved output is.
    await move(test_db, org, t["a"], "in_progress", "qa_review")
    assert (await step(test_db, org, instance_id)).ready == [t["d"]]
    await move(test_db, org, t["a"], "approved")
    after = await step(test_db, org, instance_id)
    assert (after.ready, after.waiting) == ([t["d"], t["b"]], 1)


@pytest.mark.integration
async def test_an_ended_dependency_cancels_the_chain_below_it(test_db: DbHandles, org: Org) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "b": ("a",), "c": ("b",), "e": ()})
    await step(test_db, org, instance_id)
    await move(test_db, org, t["a"], "cancelled", reason="the brief changed")
    result = await step(test_db, org, instance_id)
    assert result.cancelled == [t["b"], t["c"]]
    assert result.ready == [t["e"]]
    b, c = await load(test_db, org, t["b"]), await load(test_db, org, t["c"])
    assert (b.state, b.state_reason) == ("cancelled", "depends on a, which was cancelled")
    assert (c.state, c.state_reason) == ("cancelled", "depends on b, which was cancelled")


@pytest.mark.integration
async def test_runaway_spend_halts_and_escalates(test_db: DbHandles, org: Org) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "b": ()})
    await step(test_db, org, instance_id)
    outcome = await run(test_db, org, t["a"], services(Scripted(done(NARRATIVE))))
    assert outcome.task_state == "qa_review"
    halted = await step(test_db, org, instance_id, limit=1)
    assert halted.halted == task_graph.SPEND_LIMIT
    assert halted.spend_nanos > 1
    b = await load(test_db, org, t["b"])
    assert b.state == "blocked"
    assert b.state_reason is not None
    assert "passed the limit of 1" in b.state_reason
    async with tenant_session(system(org), test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, instance_id)
        assert instance is not None
        assert (instance.state, instance.held_from) == ("blocked", "draft")
    # A blocked graph stays stopped until a person resumes it.
    assert (await step(test_db, org, instance_id)).halted == "workflow_blocked"


class Slow:
    """Answers after a pause and counts how many calls were in flight at once."""

    name = "slow"

    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0.5)
            return done(NARRATIVE)
        finally:
            self.active -= 1


async def run_graph(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    provider: Slow | Scripted,
    request: GraphRequest,
) -> GraphReport:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    svc = AgentServices(gateway, LocalHashingEmbedder())
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, svc)
    async with orchestration, agents:
        report: GraphReport = await temporal_client.execute_workflow(
            TaskGraphWorkflow.run,
            request,
            id=f"{request.workflow_id}:{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
        )
    return report


@pytest.mark.temporal
async def test_ready_tasks_run_in_parallel_up_to_the_limit(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "b": (), "c": ()})
    provider = Slow()
    request = GraphRequest(org_id=org.org_id, instance_id=instance_id, max_parallel=2)
    report = await run_graph(temporal_client, settings, test_db, s3_store, provider, request)
    assert (report.peak_parallel, provider.peak) == (2, 2)
    assert sorted(r.task_id for r in report.ran if r.task_id) == sorted(t.values())
    assert {r.task_state for r in report.ran} == {"qa_review"}
    assert (report.halted, report.waiting) == (None, 0)


@pytest.mark.temporal
async def test_a_runaway_graph_halts_and_escalates(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
) -> None:
    instance_id, t = await graph(test_db, org, {"a": (), "b": (), "c": ()})
    provider = Scripted(*[done(NARRATIVE) for _ in range(3)])
    request = GraphRequest(
        org_id=org.org_id, instance_id=instance_id, max_parallel=1, spend_limit_nanos=1
    )
    report = await run_graph(temporal_client, settings, test_db, s3_store, provider, request)
    assert report.halted == task_graph.SPEND_LIMIT
    assert len(report.ran) == 1
    states = sorted([(await load(test_db, org, i)).state for i in t.values()])
    assert states == ["blocked", "blocked", "qa_review"]
    assert len(provider.calls) == 1
