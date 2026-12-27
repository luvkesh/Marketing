"""Agents doing workflow tasks (backlog 2.3.7): tasks hold a pinned agent and a validated input,
the agents pool runs them through Temporal, and the task's business state follows the
outcome."""

import os
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from temporalio.client import Client
from temporalio.worker import Worker

from mos.agents.models import AgentExecution
from mos.agents.runtime import InputContractError
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway import quota
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError
from mos.orchestration import agent_tasks
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices, TaskRun
from mos.orchestration.queues import task_queue
from mos.orchestration.types import AgentTaskReport, AgentTaskRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AgentTaskWorkflow
from mos.workflow import service as workflow
from mos.workflow.models import Task
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_agent_runtime import NARRATIVE, REQUEST
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def system(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)


def services(primary: Scripted, backup: Scripted | None = None) -> AgentServices:
    gateway = Gateway({"anthropic": primary, "backup": backup or primary}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def new_task(
    test_db: DbHandles,
    org: Org,
    *,
    agent_key: str = "d10.data_analyst",
    payload: Any = REQUEST,
    state: str = "assigned",
) -> UUID:
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await workflow.create_instance(
            session,
            ctx,
            brand_id=org.brand_id,
            definition_key="weekly_review",
            definition_version=1,
            trigger_type="manual",
        )
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key="analyse", agent_key=agent_key, payload=payload
        )
        for target in ("planned", "assigned", "in_progress")[
            : ("planned", "assigned", "in_progress").index(state) + 1
        ]:
            await workflow.transition(session, ctx, task, target)
        return task.id


async def load(test_db: DbHandles, org: Org, task_id: UUID) -> Task:
    async with tenant_session(system(org), test_db.app_maker) as session:
        task = await session.get(Task, task_id)
        assert task is not None
        return task


async def executions(test_db: DbHandles, org: Org, task_id: UUID) -> list[AgentExecution]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AgentExecution)
            .where(AgentExecution.task_id == task_id)
            .order_by(AgentExecution.created_at, AgentExecution.id)
        )
        return list(rows)


async def run(
    test_db: DbHandles, org: Org, task_id: UUID, svc: AgentServices, *, final: bool = False
) -> TaskRun:
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await agent_tasks.claim(session, ctx, task_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await agent_tasks.run(session, ctx, svc, task_id, final_attempt=final)


# --- adding tasks --------------------------------------------------------------------------


@pytest.mark.integration
async def test_an_agent_task_pins_the_version_and_keeps_a_valid_input(
    test_db: DbHandles, org: Org
) -> None:
    task = await load(test_db, org, await new_task(test_db, org, state="planned"))
    assert task.agent_key == "d10.data_analyst@1"
    assert task.input_contract == "data_analyst.request@1"
    assert task.input == REQUEST.model_dump(mode="json")

    with pytest.raises(InputContractError, match="question"):
        await new_task(test_db, org, payload={"calculations": []})
    with pytest.raises(ValueError, match="unknown agent"):
        await new_task(test_db, org, agent_key="d10.data_analyst@x")
    with pytest.raises(ValueError, match="unknown agent"):
        await new_task(test_db, org, agent_key="d99.nobody")


# --- running tasks -------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_valid_output_moves_the_task_to_review(test_db: DbHandles, org: Org) -> None:
    task_id = await new_task(test_db, org)
    outcome = await run(test_db, org, task_id, services(Scripted(done(NARRATIVE))))
    assert outcome.task_state == "qa_review"
    assert outcome.execution is not None
    assert outcome.execution.status == "succeeded"
    assert not outcome.retry
    (row,) = await executions(test_db, org, task_id)
    assert row.id == outcome.execution.id
    assert row.brand_id == org.brand_id
    task = await load(test_db, org, task_id)
    assert (task.state, task.state_reason) == ("qa_review", None)

    # Already done: running again changes nothing and calls no model.
    again = await run(test_db, org, task_id, services(Scripted()))
    assert again == TaskRun("qa_review")


@pytest.mark.integration
async def test_problems_block_the_task_with_a_reason(test_db: DbHandles, org: Org) -> None:
    invalid = await new_task(test_db, org)
    outcome = await run(test_db, org, invalid, services(Scripted(done("{}"), done("{}"))))
    assert outcome.task_state == "blocked"
    task = await load(test_db, org, invalid)
    assert task.state_reason == (
        "Its answer was not in a form the app can use, so it needs an analyst on your team."
    )
    assert outcome.execution is not None
    assert (outcome.execution.reason, outcome.execution.escalated_to) == (
        "invalid_output",
        "human.analyst",
    )
    assert task.held_from == "in_progress"

    rejected = await new_task(test_db, org)
    outcome = await run(
        test_db, org, rejected, services(Scripted(ProviderRejectedError("bad request")))
    )
    assert (await load(test_db, org, rejected)).state_reason == agent_tasks.PROVIDER_REFUSED

    limited = await new_task(test_db, org)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await quota.set_quota(session, org.ctx(), "day", 0, "USD", "models off")
    outcome = await run(test_db, org, limited, services(Scripted()))
    assert outcome.execution is not None
    assert outcome.execution.status == "blocked"
    assert (await load(test_db, org, limited)).state_reason == agent_tasks.QUOTA_USED


@pytest.mark.integration
async def test_an_unavailable_model_retries_until_the_final_attempt(
    test_db: DbHandles, org: Org
) -> None:
    task_id = await new_task(test_db, org)
    down = ProviderUnavailableError("down")
    first = await run(test_db, org, task_id, services(Scripted(down, down)))
    assert first.retry
    assert first.task_state == "in_progress"
    last = await run(test_db, org, task_id, services(Scripted(down, down)), final=True)
    assert not last.retry
    assert last.task_state == "blocked"
    task = await load(test_db, org, task_id)
    assert task.state_reason == agent_tasks.MODEL_DOWN
    assert [e.reason for e in await executions(test_db, org, task_id)] == [
        "unavailable",
        "unavailable",
    ]


@pytest.mark.integration
async def test_held_and_mismatched_tasks_do_not_run(test_db: DbHandles, org: Org) -> None:
    ctx = system(org)
    paused = await new_task(test_db, org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        task = await session.get(Task, paused)
        assert task is not None
        await workflow.transition(
            session, ctx, task, "paused", workflow.Evidence(reason="brand pause")
        )
    assert await run(test_db, org, paused, services(Scripted())) == TaskRun("paused")
    assert await executions(test_db, org, paused) == []

    # The input was written for another contract than the pinned agent takes.
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await workflow.create_instance(
            session,
            ctx,
            brand_id=org.brand_id,
            definition_key="weekly_review",
            definition_version=1,
            trigger_type="manual",
        )
        task = await workflow.add_task(
            session,
            ctx,
            instance,
            key="mismatch",
            agent_key="d10.data_analyst@1",
            input={"brand_name": "x"},
            input_contract="cmo.planning_request@1",
        )
        for target in ("planned", "assigned"):
            await workflow.transition(session, ctx, task, target)
        mismatched = task.id
    outcome = await run(test_db, org, mismatched, services(Scripted()))
    assert outcome == TaskRun("blocked")
    reason = (await load(test_db, org, mismatched)).state_reason
    assert reason == agent_tasks.AGENT_CANNOT_START

    with pytest.raises(ValueError, match="needs its contract"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await workflow.add_task(session, ctx, instance, key="half", input={"a": 1})


@pytest.mark.integration
async def test_a_pause_holds_agent_work_wherever_it_was_asked(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """t5-08, t2-03: every agent task runs here, whether a page, the chat, an event or a
    schedule asked for it, so a pause or the emergency stop covering the brand or the agent's
    department holds it before any model call or charge; resuming after the release runs it."""
    pauses = f"{org.base}/governance/pauses"
    elsewhere = await client.post(
        pauses,
        json={"scope_type": "department", "scope_key": "paid_media", "reason": "Ads review"},
        headers=auth(org.owner),
    )
    assert elsewhere.status_code == 201, elsewhere.text
    brand = await client.post(
        pauses,
        json={"scope_type": "brand", "brand_id": str(org.brand_id), "reason": "Hold"},
        headers=auth(org.owner),
    )
    assert brand.status_code == 201, brand.text

    task_id = await new_task(test_db, org)
    outcome = await run(test_db, org, task_id, services(Scripted()))
    assert outcome == TaskRun("blocked")
    assert await executions(test_db, org, task_id) == []
    task = await load(test_db, org, task_id)
    assert task.state_reason == agent_tasks.paused_text("brand")
    assert task.state_reason == (
        "Work is paused for this brand, so the AI did not do this. Ask again once the pause"
        " is released."
    )

    released = await client.post(
        f"{pauses}/{brand.json()['id']}/release", json={}, headers=auth(org.owner, mfa=True)
    )
    assert released.status_code == 200, released.text
    # The analyst's own department is paused now: held again, in those words.
    analytics = await client.post(
        pauses,
        json={"scope_type": "department", "scope_key": "analytics", "reason": "Data check"},
        headers=auth(org.owner),
    )
    assert analytics.status_code == 201, analytics.text
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        held = await session.get(Task, task_id)
        assert held is not None
        await workflow.transition(session, ctx, held, "in_progress")
    assert await run(test_db, org, task_id, services(Scripted())) == TaskRun("blocked")
    assert (await load(test_db, org, task_id)).state_reason == agent_tasks.paused_text("department")

    # Released, and resumed: the work runs. A pause of another department does not hold it.
    released = await client.post(
        f"{pauses}/{analytics.json()['id']}/release", json={}, headers=auth(org.owner, mfa=True)
    )
    assert released.status_code == 200, released.text
    async with tenant_session(ctx, test_db.app_maker) as session:
        held = await session.get(Task, task_id)
        assert held is not None
        await workflow.transition(session, ctx, held, "in_progress")
    outcome = await run(test_db, org, task_id, services(Scripted(done(NARRATIVE))))
    assert outcome.task_state == "qa_review"


# --- through Temporal ----------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def workers(
    client: Client, settings: Settings, test_db: DbHandles, s3_store: S3ObjectStore, svc: Any
) -> tuple[Worker, Worker]:
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=svc,
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    return (
        build_worker(client, settings, "orchestration", deps),
        build_worker(client, settings, "agents", deps),
    )


async def run_workflow(client: Client, settings: Settings, request: AgentTaskRequest) -> Any:
    return await client.execute_workflow(
        AgentTaskWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )


@pytest.mark.temporal
async def test_the_agents_pool_runs_a_task_through_an_outage(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
) -> None:
    task_id = await new_task(test_db, org)
    down = ProviderUnavailableError("down")
    svc = services(Scripted(down, down, done(NARRATIVE)))
    orchestration, agents = workers(temporal_client, settings, test_db, s3_store, svc)
    async with orchestration, agents:
        report = await run_workflow(
            temporal_client, settings, AgentTaskRequest(org_id=org.org_id, task_id=task_id)
        )
    assert isinstance(report, AgentTaskReport)
    assert (report.task_state, report.status) == ("qa_review", "succeeded")
    rows = await executions(test_db, org, task_id)
    assert [r.status for r in rows] == ["failed", "succeeded"]
    assert report.execution_id == rows[-1].id
    assert (await load(test_db, org, task_id)).state == "qa_review"


@pytest.mark.temporal
async def test_the_workflow_leaves_a_held_task_alone(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
) -> None:
    ctx = system(org)
    task_id = await new_task(test_db, org, state="planned")
    async with tenant_session(ctx, test_db.app_maker) as session:
        task = await session.get(Task, task_id)
        assert task is not None
        await workflow.transition(session, ctx, task, "cancelled", workflow.Evidence(reason="x"))
    orchestration, agents = workers(
        temporal_client, settings, test_db, s3_store, services(Scripted())
    )
    async with orchestration, agents:
        report = await run_workflow(
            temporal_client, settings, AgentTaskRequest(org_id=org.org_id, task_id=task_id)
        )
    assert report == AgentTaskReport(task_state="cancelled", task_id=task_id)
    assert await executions(test_db, org, task_id) == []


@pytest.mark.integration
async def test_a_task_that_cannot_start_says_so_in_plain_words(
    test_db: DbHandles, org: Org
) -> None:
    """Bug t4-1: people read "Unknown agent x.y", "<ref> takes <contract>" and raw errors."""
    for change, expected in (
        ({"agent_key": "d99.gone"}, agent_tasks.AGENT_GONE),
        ({"input_contract": "SomethingElse"}, agent_tasks.AGENT_CANNOT_START),
        ({"agent_key": None}, agent_tasks.NOT_SET_UP),
    ):
        task_id = await new_task(test_db, org, state="in_progress")
        async with tenant_session(system(org), test_db.app_maker) as session:
            task = await session.get(Task, task_id)
            assert task is not None
            for key, value in change.items():
                setattr(task, key, value)
        outcome = await run(test_db, org, task_id, services(Scripted()))
        assert outcome.task_state == "blocked"
        reason = (await load(test_db, org, task_id)).state_reason
        assert reason == expected
        assert "d99" not in reason
        assert "_" not in reason
