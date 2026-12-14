"""Chaos test (P2 exit criterion 1): a worker killed with SIGKILL in the middle of an agent's
model call. The workflow resumes on another worker, and the task's side effects happen once."""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from temporalio.client import Client

from mos.agents.models import AgentExecution
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.model_gateway.models import ModelUsage
from mos.orchestration.queues import task_queue
from mos.orchestration.types import AgentTaskReport, AgentTaskRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import AgentTaskWorkflow
from tests.conftest import DbHandles
from tests.test_agent_runtime import NARRATIVE
from tests.test_agent_tasks import (
    client,  # noqa: F401 (fixture)
    load,
    new_task,
    org,  # noqa: F401 (fixture)
    services,
    settings,  # noqa: F401 (fixture)
    system,
    temporal_client,  # noqa: F401 (fixture)
)
from tests.test_api_governance import Org
from tests.test_model_gateway import Scripted, done

API_DIR = Path(__file__).resolve().parents[1]


async def until(check: Path, seconds: float) -> None:
    for _ in range(int(seconds * 10)):
        if await asyncio.to_thread(check.exists):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"{check.name} did not appear within {seconds} s")


@pytest.mark.temporal
async def test_a_killed_agent_worker_s_task_finishes_once_on_another_worker(
    temporal_client: Client,  # noqa: F811
    settings: Settings,  # noqa: F811
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,  # noqa: F811
    tmp_path: Path,
) -> None:
    task_id = await new_task(test_db, org)
    marker = tmp_path / "model-called"
    doomed = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.chaos_worker",
        test_db.app_url,
        settings.temporal_task_queue_prefix,
        str(marker),
        cwd=API_DIR,
        env=os.environ.copy(),
    )
    fast = Scripted(done(NARRATIVE))
    deps = Dependencies(
        maker=test_db.app_maker, store=s3_store, limiter=None, agents=services(fast)
    )
    request = AgentTaskRequest(org_id=org.org_id, task_id=task_id, heartbeat_seconds=2)
    try:
        async with build_worker(temporal_client, settings, "orchestration", deps):
            handle = await temporal_client.start_workflow(
                AgentTaskWorkflow.run,
                request,
                id=f"{request.workflow_id}:{uuid7()}",
                task_queue=task_queue(settings, "orchestration"),
            )
            # The doomed worker claimed the task and is waiting on the model, inside the
            # transaction that would record the run.
            await until(marker, 60)
            assert (await load(test_db, org, task_id)).state == "in_progress"
            doomed.kill()
            await doomed.wait()

            async with build_worker(temporal_client, settings, "agents", deps):
                report = await asyncio.wait_for(handle.result(), timeout=60)
    finally:
        if doomed.returncode is None:
            doomed.kill()
            await doomed.wait()

    assert isinstance(report, AgentTaskReport)
    assert (report.task_state, report.status) == ("qa_review", "succeeded")
    assert len(fast.calls) == 1
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        executions = list(
            await session.scalars(select(AgentExecution).where(AgentExecution.task_id == task_id))
        )
        moves = [
            (e.data["from"], e.data["to"])
            for e in await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == task_id, AuditEvent.action == "task.transition")
                .order_by(AuditEvent.seq)
            )
        ]
        ledger = list(
            await session.scalars(
                select(ModelUsage).where(ModelUsage.generation_id == executions[0].generation_id)
            )
        )
    # One run recorded: the killed attempt's transaction was rolled back with its connection.
    assert [e.status for e in executions] == ["succeeded"]
    assert executions[0].id == report.execution_id
    assert moves == [
        ("draft", "planned"),
        ("planned", "assigned"),
        ("assigned", "in_progress"),
        ("in_progress", "qa_review"),
    ]
    assert len(ledger) == 1
    history = await handle.fetch_history()
    retried = [e for e in history.events if e.HasField("activity_task_started_event_attributes")]
    # The second attempt finished it, after the first missed its heartbeats.
    assert retried[-1].activity_task_started_event_attributes.attempt == 2
