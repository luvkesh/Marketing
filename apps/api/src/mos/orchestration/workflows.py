"""Workflow definitions. Deterministic: no IO, clocks or randomness outside Temporal's own
APIs; all of that is in activities (CLAUDE.md coding standards)."""

import asyncio
import contextlib
from datetime import timedelta
from uuid import UUID

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from mos.orchestration.activities import (
        AGENT_ATTEMPTS,
        AgentActivities,
        ApprovalActivities,
        ReviewActivities,
        SyncActivities,
    )
    from mos.orchestration.queues import sibling
    from mos.orchestration.types import (
        APPROVAL_DECIDED,
        AgentTaskReport,
        AgentTaskRequest,
        ApprovalOutcome,
        ApprovalWaitRequest,
        ReviewPlan,
        ReviewReport,
        ReviewRequest,
        SyncReport,
        SyncRequest,
    )

# Platform rate limits and outages can last a while; a sync that cannot run within a day
# is reported as failed (measurement freshness alerts pick up the gap, backlog 2.6.7).
SYNC_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=30),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(hours=1),
    maximum_attempts=12,
)


# The activity sets its own wait while the model is unavailable (doubling, at most ten
# minutes) and blocks the task on the last attempt; this interval covers crashed workers.
AGENT_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=10),
    maximum_attempts=AGENT_ATTEMPTS,
)


# Short database steps: retry a few times, then fail the workflow for a person to look at.
DB_RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=5)
DB_TIMEOUT = timedelta(minutes=2)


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
            # A killed worker is noticed within this, not after the 30 minutes.
            heartbeat_timeout=timedelta(seconds=request.heartbeat_seconds),
            retry_policy=AGENT_RETRY,
        )


@workflow.defn(name="WeeklyReview")
class WeeklyReviewWorkflow:
    """The data analyst and the CMO planner work in parallel; the Brand Guardian then reviews
    the analyst's narrative (weekly_review.py)."""

    @workflow.run
    async def run(self, request: ReviewRequest) -> ReviewReport:
        plan: ReviewPlan = await workflow.execute_activity_method(
            ReviewActivities.prepare,
            request,
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=DB_RETRY,
        )
        org, instance = request.org_id, plan.instance_id
        analyst, planner = await asyncio.gather(
            _agent_task(org, plan.analyst_task_id),
            _agent_task(org, plan.planner_task_id) if plan.planner_task_id else _nothing(),
        )
        review: AgentTaskReport | None = None
        verdict: str | None = None
        if analyst.task_state == "qa_review":
            review_task = await workflow.execute_activity_method(
                ReviewActivities.add_review,
                args=[org, instance],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if review_task is not None:
                review = await _agent_task(org, review_task)
                verdict = await workflow.execute_activity_method(
                    ReviewActivities.apply_review,
                    args=[org, instance],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        state = await workflow.execute_activity_method(
            ReviewActivities.finish,
            args=[org, instance],
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        return ReviewReport(
            instance_id=instance,
            workflow_state=state,
            analyst=analyst,
            planner=planner,
            review=review,
            verdict=verdict,
            skipped=plan.skipped,
        )


@workflow.defn(name="ApprovalWait")
class ApprovalWaitWorkflow:
    """Waits for a person's decision on one approval, or expires it at its deadline
    (ORCHESTRATION_DESIGN.md §7). Postgres holds the decision; the ``approval_decided``
    signal only says "read it now", and a missed signal is caught at the next recheck. The
    workflow that submitted the action runs this as a child with ``request.workflow_id``."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=APPROVAL_DECIDED)
    def decided(self) -> None:
        self._nudged = True

    @workflow.run
    async def run(self, request: ApprovalWaitRequest) -> ApprovalOutcome:
        org, approval = request.org_id, request.approval_id
        recheck = timedelta(seconds=request.recheck_seconds)
        while True:
            # Cleared before reading, so a signal that arrives during the read is kept.
            self._nudged = False
            outcome: ApprovalOutcome = await workflow.execute_activity_method(
                ApprovalActivities.check,
                args=[org, approval],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if outcome.status != "pending":
                return outcome
            left = outcome.expires_at - workflow.now()
            if left <= timedelta(0):
                expired: ApprovalOutcome = await workflow.execute_activity_method(
                    ApprovalActivities.expire,
                    args=[org, approval, workflow.now()],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
                if expired.status != "pending":
                    return expired
                continue
            with contextlib.suppress(asyncio.TimeoutError):
                await workflow.wait_condition(lambda: self._nudged, timeout=min(left, recheck))


async def _agent_task(org_id: UUID, task_id: UUID) -> AgentTaskReport:
    request = AgentTaskRequest(org_id=org_id, task_id=task_id)
    report: AgentTaskReport = await workflow.execute_child_workflow(
        AgentTaskWorkflow.run, request, id=request.workflow_id
    )
    return report


async def _nothing() -> None:
    return None
