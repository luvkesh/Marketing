"""Workflows with an outside action outlast a database outage (t5-01): their steps keep
trying for hours, a stop that halts spending never gives up, and a workflow that does give
up says so on its item instead of leaving it "in progress" for good. A failed run can be
started again under its id (the operator's redeliver)."""

import inspect
import os
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from temporalio import activity
from temporalio.client import Client, WorkflowFailureError
from temporalio.common import RetryPolicy, WorkflowIDConflictPolicy
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

from mos.core.config import Settings
from mos.orchestration import client as temporal
from mos.orchestration import relay, workflows
from mos.orchestration.types import EmailCampaignRequest, ReplyRequest, ReplyState


def _span(policy: RetryPolicy) -> timedelta:
    """How long the retries keep going, waits only."""
    assert policy.maximum_attempts > 0
    wait, total = policy.initial_interval, timedelta()
    cap = policy.maximum_interval or timedelta(days=1)
    for _ in range(policy.maximum_attempts - 1):
        total += wait
        wait = min(wait * policy.backoff_coefficient, cap)
    return total


def test_database_and_send_steps_keep_trying_for_hours() -> None:
    for policy in (workflows.DB_RETRY, workflows.PUBLISH_RETRY):
        assert _span(policy) >= timedelta(hours=2)
        assert policy.maximum_interval == timedelta(minutes=5)
    # Recording a failure and stopping spend never give up.
    assert workflows.CLOSE_RETRY.maximum_attempts == 0
    assert workflows.STOP_RETRY.maximum_attempts == 0
    for stop in (workflows.BudgetStopWorkflow, workflows.CampaignPauseWorkflow):
        assert "retry_policy=STOP_RETRY" in inspect.getsource(stop)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.mark.integration
async def test_a_campaign_whose_steps_keep_failing_is_recorded_as_given_up(
    temporal_client: Client,
) -> None:
    gave_up: list[tuple[str, UUID, UUID]] = []

    @activity.defn(name="email_campaign_check")
    async def check(org_id: UUID, campaign_id: UUID) -> None:
        # What is left of an outage once its retries ran out.
        raise ApplicationError("postgres is restarting", non_retryable=True)

    @activity.defn(name="gave_up")
    async def record(kind: str, org_id: UUID, item_id: UUID) -> None:
        gave_up.append((kind, org_id, item_id))

    queue = f"t5-outage-{uuid4().hex[:8]}"
    request = EmailCampaignRequest(org_id=uuid4(), campaign_id=uuid4())
    async with Worker(
        temporal_client,
        task_queue=queue,
        workflows=[workflows.EmailCampaignWorkflow],
        activities=[check, record],
    ):
        report = await temporal_client.execute_workflow(
            workflows.EmailCampaignWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=queue,
            execution_timeout=timedelta(minutes=1),
        )
    assert report.status == workflows.GAVE_UP
    assert gave_up == [("email_campaign", request.org_id, request.campaign_id)]


@pytest.mark.integration
async def test_a_failed_run_can_be_started_again_by_a_second_delivery(
    temporal_client: Client,
) -> None:
    runs: list[str] = []

    @activity.defn(name="reply_check")
    async def check(org_id: UUID, reply_id: UUID) -> ReplyState:
        runs.append("check")
        if len(runs) == 1:
            raise ApplicationError("broken", non_retryable=True)
        return ReplyState(status="sent", final=True)

    @activity.defn(name="gave_up")
    async def record(kind: str, org_id: UUID, item_id: UUID) -> None:
        raise ApplicationError("still broken", non_retryable=True)

    queue = f"t5-restart-{uuid4().hex[:8]}"
    request = ReplyRequest(org_id=uuid4(), reply_id=uuid4())

    async def start() -> object:
        return await temporal_client.execute_workflow(
            workflows.ReplyWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=queue,
            id_reuse_policy=relay.RESTART_FAILED,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            execution_timeout=timedelta(minutes=1),
        )

    async with Worker(
        temporal_client, task_queue=queue, workflows=[workflows.ReplyWorkflow],
        activities=[check, record],
    ):  # fmt: skip
        with pytest.raises(WorkflowFailureError):
            await start()
        done = await start()
    assert getattr(done, "status", None) == "sent"
    assert runs == ["check", "check"]
