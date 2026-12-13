"""Workflow definitions. Deterministic: no IO, clocks or randomness outside Temporal's own
APIs; all of that is in activities (CLAUDE.md coding standards)."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from mos.orchestration.activities import AGENT_ATTEMPTS, AgentActivities, SyncActivities
    from mos.orchestration.queues import sibling
    from mos.orchestration.types import AgentTaskReport, AgentTaskRequest, SyncReport, SyncRequest

# Platform rate limits and outages can last a while; a sync that cannot run within a day
# is reported as failed (measurement freshness alerts pick up the gap, backlog 2.6.7).
SYNC_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=30),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(hours=1),
    maximum_attempts=12,
)


# The activity sets its own wait while the model is unavailable (doubling, at most ten
# minutes) and blocks the task on the last attempt; this interval covers crashes.
AGENT_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=30),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=10),
    maximum_attempts=AGENT_ATTEMPTS,
)


@workflow.defn(name="IntegrationSync")
class IntegrationSyncWorkflow:
    @workflow.run
    async def run(self, request: SyncRequest) -> SyncReport:
        return await workflow.execute_activity_method(
            SyncActivities.sync,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=SYNC_RETRY,
        )


@workflow.defn(name="AgentTask")
class AgentTaskWorkflow:
    """Runs the agent of one task on the agents pool. The task's state in Postgres is the
    business state; this run only drives it."""

    @workflow.run
    async def run(self, request: AgentTaskRequest) -> AgentTaskReport:
        return await workflow.execute_activity_method(
            AgentActivities.run_task,
            request,
            task_queue=sibling(workflow.info().task_queue, "agents"),
            # A tool loop makes up to 12 model calls.
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=AGENT_RETRY,
        )
