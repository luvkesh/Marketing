"""Temporal integration (backlog 2.2.1): worker pools on their own task queues, connector
syncs as durable workflows, and a stopped worker's work resumed by the next one."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from temporalio.client import Client, WorkflowFailureError
from temporalio.exceptions import ActivityError, ApplicationError
from temporalio.worker import Worker

from mos.connectors import simulated
from mos.connectors.sdk import Account, RateLimitedError, SyncResult, SyncWindow
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.integrations.models import IntegrationAccount
from mos.orchestration import client as temporal
from mos.orchestration.activities import as_application_error
from mos.orchestration.queues import sibling, task_queue
from mos.orchestration.types import SyncRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import IntegrationSyncWorkflow
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import connect, make_org

# --- without a server ----------------------------------------------------------------------


def test_problems_map_to_retryable_or_final_errors() -> None:
    limited = as_application_error(
        ProblemError(429, "rate_limited", "slow down", {"retry_after_seconds": 30})
    )
    assert (limited.type, limited.non_retryable) == ("rate_limited", False)
    assert limited.next_retry_delay == timedelta(seconds=30)
    assert not as_application_error(ProblemError(503, "platform_unavailable", "x")).non_retryable
    for code in ("integration_expired", "sync_refused", "integration_not_connected"):
        assert as_application_error(ProblemError(409, code, "x")).non_retryable


def test_pools_have_their_own_queues() -> None:
    settings = Settings(environment="ci", temporal_task_queue_prefix="mos-staging")
    assert task_queue(settings, "connectors") == "mos-staging-connectors"
    assert sibling("mos-staging-orchestration", "connectors") == "mos-staging-connectors"
    request = SyncRequest(
        org_id=uuid7(),
        brand_id=uuid7(),
        account_id=UUID(int=7),
        resource="daily_metrics",
        window_start=date(2026, 7, 1),
        window_end=date(2026, 7, 31),
    )
    assert request.workflow_id == (
        "integration-sync:00000000-0000-0000-0000-000000000007:daily_metrics:2026-07-01:2026-07-31"
    )


async def test_hosted_environments_reach_temporal_over_tls() -> None:
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
    )
    with pytest.raises(ValueError, match="TLS"):
        await temporal.connect(hosted)


# --- against a Temporal dev server ---------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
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
    # A prefix per test keeps task queues apart on a shared server.
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
def deps(test_db: DbHandles, s3_store: S3ObjectStore) -> Dependencies:
    return Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)


def workers(client: Client, settings: Settings, deps: Dependencies) -> tuple[Worker, Worker]:
    return (
        build_worker(client, settings, "orchestration", deps),
        build_worker(client, settings, "connectors", deps),
    )


async def sync_request(client: AsyncClient, org: Org, suffix: str = "") -> SyncRequest:
    account = await connect(client, org, suffix)
    return SyncRequest(
        org_id=org.org_id,
        brand_id=org.brand_id,
        account_id=UUID(account["id"]),
        resource="daily_metrics",
        window_start=date(2026, 7, 1),
        window_end=date(2026, 7, 30),
    )


async def run_sync(temporal_client: Client, settings: Settings, request: SyncRequest) -> Any:
    return await temporal_client.execute_workflow(
        IntegrationSyncWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )


@pytest.mark.temporal
async def test_a_sync_runs_as_a_workflow_across_both_pools(
    temporal_client: Client, settings: Settings, deps: Dependencies, client: AsyncClient, org: Org
) -> None:
    request = await sync_request(client, org)
    orchestration, connectors = workers(temporal_client, settings, deps)
    async with orchestration, connectors:
        first = await run_sync(temporal_client, settings, request)
        again = await run_sync(temporal_client, settings, request)
    assert first.created
    assert first.written > 0
    # Measurement is idempotent: the same window and payload is the same run.
    assert (again.created, again.sync_run_id) == (False, first.sync_run_id)


@pytest.mark.temporal
async def test_a_stopped_worker_s_sync_is_finished_by_the_next_worker(
    temporal_client: Client,
    settings: Settings,
    deps: Dependencies,
    client: AsyncClient,
    org: Org,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = await sync_request(client, org)
    attempts: list[int] = []
    first_attempt = asyncio.Event()
    original = simulated.SimulatedSocial.sync

    async def limited_once(
        self: simulated.SimulatedSocial, account: Account, resource: str, window: SyncWindow
    ) -> SyncResult:
        attempts.append(1)
        if len(attempts) == 1:
            first_attempt.set()
            raise RateLimitedError(2)
        return await original(self, account, resource, window)

    monkeypatch.setattr(simulated.SimulatedSocial, "sync", limited_once)
    handle = await temporal_client.start_workflow(
        IntegrationSyncWorkflow.run,
        request,
        id=f"{request.workflow_id}:{uuid7()}",
        task_queue=task_queue(settings, "orchestration"),
    )
    orchestration, connectors = workers(temporal_client, settings, deps)
    async with orchestration, connectors:
        await asyncio.wait_for(first_attempt.wait(), timeout=30)
    # Both workers are gone while the workflow waits out the rate limit.
    orchestration, connectors = workers(temporal_client, settings, deps)
    async with orchestration, connectors:
        report = await asyncio.wait_for(handle.result(), timeout=60)
    assert report.created
    assert len(attempts) == 2


@pytest.mark.temporal
async def test_an_expired_sign_in_fails_the_sync_without_retries(
    temporal_client: Client,
    settings: Settings,
    deps: Dependencies,
    client: AsyncClient,
    org: Org,
    test_db: DbHandles,
) -> None:
    request = await sync_request(client, org, ":auth_expired")
    orchestration, connectors = workers(temporal_client, settings, deps)
    async with orchestration, connectors:
        with pytest.raises(WorkflowFailureError) as exc:
            await run_sync(temporal_client, settings, request)
    activity_error = exc.value.cause
    assert isinstance(activity_error, ActivityError)
    assert isinstance(activity_error.cause, ApplicationError)
    assert activity_error.cause.type == "integration_expired"
    # The expiry was committed before the activity failed, so the gateway sees it.
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        account = await session.get(IntegrationAccount, request.account_id)
    assert account is not None
    assert account.status == "expired"
