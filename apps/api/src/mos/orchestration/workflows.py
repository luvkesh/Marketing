"""Workflow definitions. Deterministic: no IO, clocks or randomness outside Temporal's own
APIs; all of that is in activities (CLAUDE.md coding standards)."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from uuid import UUID

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, ChildWorkflowError

with workflow.unsafe.imports_passed_through():
    from mos.orchestration.activities import (
        AGENT_ATTEMPTS,
        TURN_ATTEMPTS,
        AccountSyncActivities,
        AdaptationProductionActivities,
        AdCampaignActivities,
        AdCampaignCheckActivities,
        AdDecisionActivities,
        AdDecisionCheckActivities,
        AdOutcomesActivities,
        AdReviewActivities,
        AgentActivities,
        ApprovalActivities,
        AssistantActivities,
        AssistantTurnActivities,
        AuditActivities,
        BrandScanActivities,
        BudgetStopActivities,
        BusinessDraftActivities,
        CampaignPauseActivities,
        CaptureActivities,
        ChangeActivities,
        ChangeCheckActivities,
        CommunityTriageActivities,
        ContentProductionActivities,
        CrmSyncActivities,
        CrmSyncCheckActivities,
        DeletionActivities,
        DraftNotesActivities,
        EmailCampaignActivities,
        EmailCampaignCheckActivities,
        EmailTestSendActivities,
        EmailTestSendCheckActivities,
        ExportActivities,
        GaveUpActivities,
        GraphActivities,
        LeadHuntActivities,
        ListingUpdateActivities,
        ListingUpdateCheckActivities,
        MonthKitActivities,
        MonthlyPlanActivities,
        OpportunitySuggestionActivities,
        OrderReadingActivities,
        ProfileDraftActivities,
        PromptRefinementActivities,
        PublishActivities,
        PublishCheckActivities,
        QaTeamActivities,
        RadarReadActivities,
        RecoveryActivities,
        ReleaseActivities,
        ReplyActivities,
        ReplyCheckActivities,
        ResearchQuestionActivities,
        ReviewActivities,
        ReviewReplyActivities,
        ReviewReplyCheckActivities,
        SalesAssistantActivities,
        ScheduledTaskActivities,
        SeoSuggestionActivities,
        SiteAuditActivities,
        SiteChangeActivities,
        SiteChangeCheckActivities,
        SiteReadActivities,
        SpendCheckActivities,
        SyncActivities,
        TranslationDraftActivities,
        TrendScoutActivities,
        VideoDirectorActivities,
        WhatsAppBroadcastActivities,
        WhatsAppBroadcastCheckActivities,
        WhatsAppTemplateActivities,
        WhatsAppTemplateCheckActivities,
    )
    from mos.orchestration.queues import sibling
    from mos.orchestration.types import (
        ACCOUNT_CHANGED,
        AD_CAMPAIGN_CHANGED,
        AD_DECISION_CHANGED,
        APPROVAL_DECIDED,
        CHANGE_CHANGED,
        CRM_SYNC_CHANGED,
        DELETION_CHANGED,
        EMAIL_CAMPAIGN_CHANGED,
        GRAPH_CHANGED,
        LISTING_UPDATE_CHANGED,
        PUBLICATION_CHANGED,
        REPLY_CHANGED,
        REVIEW_REPLY_CHANGED,
        SITE_CHANGE_CHANGED,
        WHATSAPP_BROADCAST_CHANGED,
        WHATSAPP_TEMPLATE_CHANGED,
        AccountSyncReport,
        AccountSyncRequest,
        AdaptationProductionReport,
        AdaptationProductionRunRequest,
        AdaptationProductionStep,
        AdCampaignRequest,
        AdDecisionRequest,
        AdOutcomesReport,
        AdOutcomesRequest,
        AdReviewReport,
        AdReviewRequest,
        AdReviewStep,
        AgentTaskReport,
        AgentTaskRequest,
        ApprovalOutcome,
        ApprovalWaitRequest,
        AssistantTurnReport,
        AssistantTurnRunRequest,
        AssistantTurnStep,
        AuditVerifyReport,
        BrandScanReport,
        BrandScanRequest,
        BudgetStopRequest,
        BusinessDraftRunRequest,
        CampaignPauseReport,
        CampaignPauseRequest,
        CampaignPauseRound,
        ChangeReport,
        ChangeState,
        ClaimedRuns,
        CommunityTriageReport,
        CommunityTriageRequest,
        CommunityTriageStep,
        ContentProductionReport,
        ContentProductionRunRequest,
        ContentProductionStep,
        CrmSyncRequest,
        DataExportReport,
        DataExportRequest,
        DraftNotesReport,
        DraftNotesRunRequest,
        DraftNotesStep,
        DueOrganizations,
        EmailCampaignRequest,
        EmailTestSendRequest,
        FreshnessOutcome,
        GraphReport,
        GraphRequest,
        GraphStep,
        LeadHuntsReport,
        LeadHuntsRound,
        ListingUpdateRequest,
        MonthKitReport,
        MonthKitRunRequest,
        MonthKitStep,
        MonthlyPlanReport,
        MonthlyPlanRunRequest,
        MonthlyPlanStep,
        OpportunitySuggestionReport,
        OpportunitySuggestionRunRequest,
        OpportunitySuggestionStep,
        OrderReadingsReport,
        OrderReadingsRound,
        OrgDeletionCheck,
        OrgDeletionReport,
        OrgDeletionRequest,
        ProfileDraftReport,
        ProfileDraftRunRequest,
        ProfileDraftStep,
        PromptRefinementRunRequest,
        PublicationChangeRequest,
        PublicationState,
        PublishReport,
        PublishRequest,
        QaTeamReport,
        QaTeamRunRequest,
        QaTeamStep,
        RadarReadReport,
        RadarReadRequest,
        RecoveryReport,
        RecoveryRound,
        ReplyReport,
        ReplyRequest,
        ReplyState,
        ResearchQuestionReport,
        ResearchQuestionRunRequest,
        ResearchQuestionStep,
        RetentionReport,
        ReviewPlan,
        ReviewReplyRequest,
        ReviewReport,
        ReviewRequest,
        SalesAssistantReport,
        SalesAssistantRequest,
        SalesAssistantStep,
        ScheduledRunReport,
        ScheduledTasksReport,
        SeoSuggestionReport,
        SeoSuggestionRequest,
        SeoSuggestionStep,
        SignInReleaseReport,
        SignInReleaseRequest,
        SiteAuditReport,
        SiteAuditRequest,
        SiteChangeRequest,
        SiteReadPlan,
        SiteReadReport,
        SiteReadRequest,
        SpendCheckReport,
        SpendCheckRequest,
        SyncPlan,
        SyncReport,
        SyncRequest,
        TranslationDraftReport,
        TranslationDraftRequest,
        TranslationDraftStep,
        TrendScoutRunRequest,
        VideoDirectorRunRequest,
        WebCaptureReport,
        WebCaptureRequest,
        WhatsAppBroadcastRequest,
        WhatsAppTemplateRequest,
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


# Database steps (t5-01): a Postgres restart, a failover or a long migration lock must not
# end the work for good, so they back off to five minutes and keep trying for about three
# hours (2 s doubling, then 5 min) before the workflow gives up and says so on its item.
DB_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=40,
)
# The step that records a failure, and steps that stop spending money (a hard-budget stop,
# a pause that pauses the ad platform): retried until they get through.
CLOSE_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,
)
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


@workflow.defn(name="RadarRead")
class RadarReadWorkflow:
    """Reads one live Spark Radar account in the connector worker. The outbox relay starts
    it on ``radar.read_requested``; a running read is joined."""

    @workflow.run
    async def run(self, request: RadarReadRequest) -> RadarReadReport:
        return await workflow.execute_activity_method(
            RadarReadActivities.read,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=SYNC_RETRY,
        )


@workflow.defn(name="SignInRelease")
class SignInReleaseWorkflow:
    """Revokes a released sign-in's grant at the provider when no other sign-in of the same
    person uses it, then deletes the sign-in (``integration.sign_in_released``, started by
    the outbox relay). If the provider stays unavailable, the sign-in is deleted anyway:
    holding it longer is worse than leaving the grant for the person to remove."""

    @workflow.run
    async def run(self, request: SignInReleaseRequest) -> SignInReleaseReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        try:
            done: SignInReleaseReport = await workflow.execute_activity_method(
                ReleaseActivities.release,
                request,
                task_queue=connectors,
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=request.retry_seconds),
                    backoff_coefficient=2.0,
                    maximum_interval=timedelta(minutes=15),
                    maximum_attempts=request.attempts,
                    non_retryable_error_types=["credentials_unavailable"],
                ),
            )
            return done
        except ActivityError:
            given_up: SignInReleaseReport = await workflow.execute_activity_method(
                ReleaseActivities.release,
                request.model_copy(update={"give_up": True}),
                task_queue=connectors,
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=DB_RETRY,
            )
            return given_up


# The AccountSync change that reads comments between rounds (First Hello); runs started
# before it replay without it.
FAST_READS = "account-sync-fast-reads"
# Fast reads one run makes before it continues as new (each is a child workflow).
MAX_FAST_READS_PER_RUN = 400


@workflow.defn(name="AccountSync")
class AccountSyncWorkflow:
    """Scheduled syncs of one connected account (backlog 2.6.7). Every interval (the
    connector's, 6 hours by default) it syncs each resource over the latest complete days
    as an ``IntegrationSync`` child, then reviews the source's freshness, which sends one
    alert when the source goes stale and one when that is over. A sync still retrying (rate
    limits, outages) is not started again, and the round does not wait past the interval
    for it. An expired account is reviewed but not synced. Ends when the account is
    revoked; continues as new every ``rounds_per_run`` rounds. The ``account_changed``
    signal starts the next round at once (reconnected, revoked)."""

    def __init__(self) -> None:
        self._changed = False
        self._running: dict[str, asyncio.Task[SyncReport]] = {}

    @workflow.signal(name=ACCOUNT_CHANGED)
    def changed(self) -> None:
        self._changed = True

    @workflow.run
    async def run(self, request: AccountSyncRequest) -> AccountSyncReport:
        report = AccountSyncReport()
        for _ in range(request.rounds_per_run):
            self._changed = False
            started = workflow.now()
            plan: SyncPlan = await workflow.execute_activity_method(
                AccountSyncActivities.plan,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if not plan.active:
                self._collect(report)
                report.ended = plan.status
                return report
            report.rounds += 1
            if plan.sync and plan.window_start and plan.window_end:
                for resource in plan.resources:
                    if resource in self._running:
                        continue
                    sync = SyncRequest(
                        org_id=request.org_id,
                        brand_id=request.brand_id,
                        account_id=request.account_id,
                        resource=resource,
                        window_start=plan.window_start,
                        window_end=plan.window_end,
                    )
                    self._running[resource] = asyncio.create_task(_sync(sync))
                    report.syncs_started += 1
            interval = timedelta(seconds=plan.interval_seconds)
            if self._running:
                await workflow.wait(list(self._running.values()), timeout=interval.total_seconds())
            self._collect(report)
            if plan.data_source_id is not None:
                review: FreshnessOutcome = await workflow.execute_activity_method(
                    AccountSyncActivities.review,
                    args=[request.org_id, plan.data_source_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
                if review.alert is not None:
                    report.alerts.append(review.alert)
            await self._between_rounds(request, plan, started + interval, report)
            if report.fast_reads >= MAX_FAST_READS_PER_RUN:
                break  # keeps the run's history short
        # Syncs still retrying carry on by themselves (abandoned, not cancelled).
        workflow.continue_as_new(request)

    async def _between_rounds(
        self, request: AccountSyncRequest, plan: SyncPlan, due: datetime, report: AccountSyncReport
    ) -> None:
        """Waits for the next round, or a change. With fast resources (comments, while the
        brand has First Hello on) it reads them meanwhile every ``fast_interval_seconds``,
        over yesterday and today, so a new comment waits minutes, not hours."""
        fast = plan.fast_resources if plan.sync and workflow.patched(FAST_READS) else []
        while not self._changed:
            left = due - workflow.now()
            if left <= timedelta(0) or report.fast_reads >= MAX_FAST_READS_PER_RUN:
                return
            wait = left
            if fast:
                today = workflow.now().date()
                for resource in fast:
                    key = f"fast:{resource}"
                    if key in self._running:
                        continue
                    read = SyncRequest(
                        org_id=request.org_id,
                        brand_id=request.brand_id,
                        account_id=request.account_id,
                        resource=resource,
                        window_start=today - timedelta(days=1),
                        window_end=today,
                    )
                    self._running[key] = asyncio.create_task(_sync(read))
                    report.fast_reads += 1
                wait = min(left, timedelta(seconds=plan.fast_interval_seconds))
            with contextlib.suppress(asyncio.TimeoutError):
                await workflow.wait_condition(lambda: self._changed, timeout=wait)
            self._collect(report)

    def _collect(self, report: AccountSyncReport) -> None:
        """Forgets finished syncs, counting the ones that failed."""
        for resource, task in list(self._running.items()):
            if task.done():
                if task.exception() is not None:
                    report.syncs_failed += 1
                del self._running[resource]


async def _sync(request: SyncRequest) -> SyncReport:
    report: SyncReport = await workflow.execute_child_workflow(
        IntegrationSyncWorkflow.run,
        request,
        id=request.workflow_id,
        # A sync outlives a run that continues as new or ends; it stops by itself once the
        # account is no longer connected.
        parent_close_policy=workflow.ParentClosePolicy.ABANDON,
    )
    return report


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
    outbox relay (``mos.orchestration.relay``) starts it under ``request.workflow_id`` when the
    approval is requested, and sends the signal when it is decided."""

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


# More rounds than a graph can need: each round starts or finishes at least one task.
MAX_GRAPH_ROUNDS = 1_000


@workflow.defn(name="TaskGraph")
class TaskGraphWorkflow:
    """Runs a workflow instance's agent tasks in dependency order, at most
    ``max_parallel`` at a time, each as an ``AgentTask`` child (task_graph.py). Ends when
    nothing more can run without people, or when the spend guard halts the graph. The
    ``graph_changed`` signal (sent by the outbox relay after a review, a new task or a
    resume) makes it read the graph again before it ends; after it ended, the relay starts
    it again under the same id."""

    def __init__(self) -> None:
        self._changed = False

    @workflow.signal(name=GRAPH_CHANGED)
    def changed(self) -> None:
        self._changed = True

    @workflow.run
    async def run(self, request: GraphRequest) -> GraphReport:
        report = GraphReport(instance_id=request.instance_id)
        running: dict[UUID, asyncio.Task[AgentTaskReport]] = {}
        for _ in range(MAX_GRAPH_ROUNDS):
            # Cleared before reading, so a signal that arrives during the read is kept.
            self._changed = False
            step: GraphStep = await workflow.execute_activity_method(
                GraphActivities.step,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            report.cancelled.extend(step.cancelled)
            report.waiting, report.spend_nanos = step.waiting, step.spend_nanos
            if step.halted is None:
                for task_id in step.ready:
                    if task_id not in running and len(running) < request.max_parallel:
                        running[task_id] = asyncio.create_task(_agent_task(request.org_id, task_id))
                report.peak_parallel = max(report.peak_parallel, len(running))
            else:
                report.halted = step.halted
            if not running:
                if self._changed:
                    continue
                return report
            # A halted graph lets the tasks already running finish; they are paid for.
            when = "ALL_COMPLETED" if step.halted else "FIRST_COMPLETED"
            finished, _ = await workflow.wait(list(running.values()), return_when=when)
            for task_id, child in list(running.items()):
                if child in finished:
                    report.ran.append(_outcome(task_id, child))
                    del running[task_id]
            if step.halted:
                return report
        raise RuntimeError("the task graph did not settle")


def _outcome(task_id: UUID, child: "asyncio.Task[AgentTaskReport]") -> AgentTaskReport:
    """A child that failed (a bug, not an agent outcome) is reported, not raised, so the
    other tasks of the graph go on; its dependents keep waiting."""
    if child.exception() is not None:
        return AgentTaskReport(
            task_id=task_id, task_state="unknown", reason="the agent task workflow failed"
        )
    return child.result()


async def _agent_task(org_id: UUID, task_id: UUID) -> AgentTaskReport:
    request = AgentTaskRequest(org_id=org_id, task_id=task_id)
    report: AgentTaskReport = await workflow.execute_child_workflow(
        AgentTaskWorkflow.run, request, id=request.workflow_id
    )
    return report


async def _nothing() -> None:
    return None


# Building an export reads every table once; a crashed worker is noticed by its heartbeats.
EXPORT_ATTEMPTS = 3
EXPORT_TIMEOUT = timedelta(minutes=30)
EXPORT_HEARTBEAT = timedelta(minutes=1)
EXPORT_FAILED = (
    "The export could not be made. Try again later; if it keeps failing, contact support."
)


@workflow.defn(name="DataExport")
class DataExportWorkflow:
    """Builds one organization data export (backlog 1.7.2). The outbox relay starts it under
    ``request.workflow_id`` when an owner asks; a failed build is recorded so the owner can
    ask again."""

    @workflow.run
    async def run(self, request: DataExportRequest) -> DataExportReport:
        try:
            built: DataExportReport = await workflow.execute_activity_method(
                ExportActivities.build,
                request,
                start_to_close_timeout=EXPORT_TIMEOUT,
                heartbeat_timeout=EXPORT_HEARTBEAT,
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=request.retry_seconds),
                    maximum_attempts=EXPORT_ATTEMPTS,
                ),
            )
            return built
        except ActivityError as err:
            cause = err.cause
            # Only our own explanation reaches the owner, never an internal error's text.
            reason = EXPORT_FAILED
            if isinstance(cause, ApplicationError) and cause.type == "export_too_large":
                reason = cause.message
            failed: DataExportReport = await workflow.execute_activity_method(
                ExportActivities.fail,
                args=[request, reason],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
            return failed


# Why a page could not be read (mos.research.fetch FetchUnavailableError codes); anything
# else is recorded as a generic failure, so no internal error text reaches people.
CAPTURE_UNAVAILABLE = frozenset(
    {"dns", "timeout", "unreachable", "http_status", "robots_unreachable"}
)
CAPTURE_FAILED = "capture_error"


@workflow.defn(name="WebCapture")
class WebCaptureWorkflow:
    """Reads one requested web page into research (backlog 3.1.3), started by the outbox
    relay under ``request.workflow_id``. The fetch runs on the connectors pool; while the
    page or its robots.txt cannot be reached it is retried, then recorded as failed."""

    @workflow.run
    async def run(self, request: WebCaptureRequest) -> WebCaptureReport:
        return await _read_page(request)


def _fetch_retry(retry_seconds: int, attempts: int) -> RetryPolicy:
    return RetryPolicy(
        initial_interval=timedelta(seconds=retry_seconds),
        backoff_coefficient=2.0,
        maximum_interval=timedelta(minutes=10),
        maximum_attempts=attempts,
    )


def _fetch_failure(err: ActivityError) -> tuple[str, str | None]:
    cause = err.cause
    if isinstance(cause, ApplicationError) and cause.type in CAPTURE_UNAVAILABLE:
        return cause.type or CAPTURE_FAILED, cause.message
    return CAPTURE_FAILED, None


async def _read_page(request: WebCaptureRequest) -> WebCaptureReport:
    """Captures one page on the connectors pool, retried while it cannot be reached, then
    recorded as failed."""
    try:
        done: WebCaptureReport = await workflow.execute_activity_method(
            CaptureActivities.capture,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=_fetch_retry(request.retry_seconds, request.attempts),
        )
        return done
    except ActivityError as err:
        reason, detail = _fetch_failure(err)
        failed: WebCaptureReport = await workflow.execute_activity_method(
            CaptureActivities.fail,
            args=[request, reason, detail],
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=CLOSE_RETRY,
        )
        return failed


@workflow.defn(name="SiteRead")
class SiteReadWorkflow:
    """Reads the brand's own website into research (backlog 3.2.1), started by the outbox
    relay under ``request.workflow_id``: robots.txt and the sitemaps name the pages (on the
    connectors pool), each page is then captured like any web page, one at a time with a
    pause between them, and the read is closed once every page has an outcome."""

    @workflow.run
    async def run(self, request: SiteReadRequest) -> SiteReadReport:
        try:
            plan: SiteReadPlan = await workflow.execute_activity_method(
                SiteReadActivities.discover,
                request,
                task_queue=sibling(workflow.info().task_queue, "connectors"),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=_fetch_retry(request.retry_seconds, request.attempts),
            )
        except ActivityError as err:
            reason, detail = _fetch_failure(err)
            failed: SiteReadReport = await workflow.execute_activity_method(
                SiteReadActivities.fail,
                args=[request, reason, detail],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
            return failed
        for n, capture_id in enumerate(plan.capture_ids):
            if n and request.pause_seconds:
                await workflow.sleep(timedelta(seconds=request.pause_seconds))
            await _read_page(
                WebCaptureRequest(
                    org_id=request.org_id,
                    capture_id=capture_id,
                    retry_seconds=request.retry_seconds,
                    attempts=request.attempts,
                )
            )
        done: SiteReadReport = await workflow.execute_activity_method(
            SiteReadActivities.finish,
            request,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        return done


# Up to 50 pages, each parsed in a child process with a wall limit of 60 seconds.
AUDIT_TIMEOUT = timedelta(minutes=60)
AUDIT_HEARTBEAT = timedelta(minutes=2)


@workflow.defn(name="SiteAudit")
class SiteAuditWorkflow:
    """Audits the brand's site from a finished read of it (backlog 6.3.3), started by the
    outbox relay under ``request.workflow_id`` when the read finishes. The audit is one
    activity: it reads what the read stored and records the issues in one transaction, so a
    retry finds the audit it made."""

    @workflow.run
    async def run(self, request: SiteAuditRequest) -> SiteAuditReport:
        report: SiteAuditReport = await workflow.execute_activity_method(
            SiteAuditActivities.run,
            request,
            start_to_close_timeout=AUDIT_TIMEOUT,
            heartbeat_timeout=AUDIT_HEARTBEAT,
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=30), maximum_attempts=3),
        )
        return report


@workflow.defn(name="BrandScan")
class BrandScanWorkflow:
    """Scans the brand's own site for its profile from a finished read of it (backlog 1.4.7),
    started by the outbox relay under ``request.workflow_id`` when the read finishes. One
    activity on the connectors pool (it fetches the home page's style sheets): it parses the
    stored pages and records the scan in one transaction, so a retry finds the scan it made."""

    @workflow.run
    async def run(self, request: BrandScanRequest) -> BrandScanReport:
        report: BrandScanReport = await workflow.execute_activity_method(
            BrandScanActivities.run,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=AUDIT_TIMEOUT,
            heartbeat_timeout=AUDIT_HEARTBEAT,
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=30), maximum_attempts=3),
        )
        return report


# Two planner attempts and one review; the bound stops a step that keeps asking for more.
PLAN_STEPS = 5
PLAN_FAILED = "The planning workflow failed. Ask for the plan again."


@workflow.defn(name="MonthlyPlan")
class MonthlyPlanWorkflow:
    """Drafts one requested monthly plan (monthly_plan.py, backlog 3.4.3), started by the
    outbox relay under ``request.workflow_id``: the CMO monthly planner drafts, code checks
    every item (one retry with the reasons), the Brand Guardian reviews, and the Action
    Gateway decides. A step that fails fails the plan, so a person can ask again."""

    @workflow.run
    async def run(self, request: MonthlyPlanRunRequest) -> MonthlyPlanReport:
        try:
            step: MonthlyPlanStep = await workflow.execute_activity_method(
                MonthlyPlanActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            for _ in range(PLAN_STEPS):
                if step.next == "done" or step.task_id is None:
                    break
                await _agent_task(request.org_id, step.task_id)
                after = (
                    MonthlyPlanActivities.check
                    if step.next == "draft"
                    else MonthlyPlanActivities.decide
                )
                step = await workflow.execute_activity_method(
                    after,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            if step.next != "done":
                step = await _plan_failed(request)
        except (ActivityError, ChildWorkflowError):
            step = await _plan_failed(request)
        return MonthlyPlanReport(
            plan_id=request.plan_id, status=step.status, attempts=step.attempts, reason=step.reason
        )


async def _plan_failed(request: MonthlyPlanRunRequest) -> MonthlyPlanStep:
    failed: MonthlyPlanStep = await workflow.execute_activity_method(
        MonthlyPlanActivities.fail,
        args=[request, PLAN_FAILED],
        start_to_close_timeout=DB_TIMEOUT,
        retry_policy=CLOSE_RETRY,
    )
    return failed


# Per cycle the copywriter and the QA team's two reviewers: 3 x 3 agent steps, and one over.
PRODUCTION_STEPS = 10
PRODUCTION_FAILED = "The content production workflow failed. Ask again."


@workflow.defn(name="ContentProduction")
class ContentProductionWorkflow:
    """Produces master content for one approved brief (content_production.py, backlog
    4.1.4), started by the outbox relay under ``request.workflow_id``: the copywriter
    writes, the QA checks run, the QA team reviews, and a failed cycle goes back to
    the copywriter until the third, which escalates. The version waits in QA for a person.
    A step that fails fails the production, so a person can ask again."""

    @workflow.run
    async def run(self, request: ContentProductionRunRequest) -> ContentProductionReport:
        try:
            step: ContentProductionStep = await workflow.execute_activity_method(
                ContentProductionActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            for _ in range(PRODUCTION_STEPS):
                if step.next == "done" or step.task_id is None:
                    break
                await _agent_task(request.org_id, step.task_id)
                after = (
                    ContentProductionActivities.written
                    if step.next == "write"
                    else ContentProductionActivities.reviewed
                )
                step = await workflow.execute_activity_method(
                    after,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            if step.next != "done":
                step = await _production_failed(request)
        except (ActivityError, ChildWorkflowError):
            step = await _production_failed(request)
        return ContentProductionReport(
            production_id=request.production_id,
            status=step.status,
            cycles=step.cycles,
            reason=step.reason,
        )


async def _production_failed(request: ContentProductionRunRequest) -> ContentProductionStep:
    failed: ContentProductionStep = await workflow.execute_activity_method(
        ContentProductionActivities.fail,
        args=[request, PRODUCTION_FAILED],
        start_to_close_timeout=DB_TIMEOUT,
        retry_policy=CLOSE_RETRY,
    )
    return failed


# Three cycles of one writing task and two reviews per format (at most 10 formats).
ADAPTATION_STEPS = 3 * (1 + 2 * 10)
ADAPTATION_FAILED = "The adaptation production workflow failed. Ask again."


@workflow.defn(name="AdaptationProduction")
class AdaptationProductionWorkflow:
    """Adapts approved master content to the formats a person asked for
    (adaptation_production.py, backlog 4.2.2), started by the outbox relay under
    ``request.workflow_id``: the social writer adapts every format still to write, the QA
    checks run, the Brand Guardian reviews each adaptation that passed them, and failing
    formats go back to the writer until the third cycle, which escalates. The adaptations
    wait in QA for a person. A step that fails fails the production, so a person can ask
    again."""

    @workflow.run
    async def run(self, request: AdaptationProductionRunRequest) -> AdaptationProductionReport:
        try:
            step: AdaptationProductionStep = await workflow.execute_activity_method(
                AdaptationProductionActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            for _ in range(ADAPTATION_STEPS):
                if step.next == "done" or step.task_id is None:
                    break
                await _agent_task(request.org_id, step.task_id)
                after = (
                    AdaptationProductionActivities.written
                    if step.next == "write"
                    else AdaptationProductionActivities.reviewed
                )
                step = await workflow.execute_activity_method(
                    after,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            if step.next != "done":
                step = await _adaptation_failed(request)
        except (ActivityError, ChildWorkflowError):
            step = await _adaptation_failed(request)
        return AdaptationProductionReport(
            production_id=request.production_id,
            status=step.status,
            cycles=step.cycles,
            reason=step.reason,
        )


async def _adaptation_failed(request: AdaptationProductionRunRequest) -> AdaptationProductionStep:
    failed: AdaptationProductionStep = await workflow.execute_activity_method(
        AdaptationProductionActivities.fail,
        args=[request, ADAPTATION_FAILED],
        start_to_close_timeout=DB_TIMEOUT,
        retry_policy=CLOSE_RETRY,
    )
    return failed


QUESTION_FAILED = "The research workflow failed. Ask the question again."


@workflow.defn(name="ResearchQuestion")
class ResearchQuestionWorkflow:
    """Researches one question a person asked (research_question.py, backlog 3.1.5),
    started by the outbox relay under ``request.workflow_id``: the research agent reads the
    question's sources with its tools and answers; its findings wait on the question for
    people. A step that fails fails the question, so a person can ask again."""

    @workflow.run
    async def run(self, request: ResearchQuestionRunRequest) -> ResearchQuestionReport:
        try:
            step: ResearchQuestionStep = await workflow.execute_activity_method(
                ResearchQuestionActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "research" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    ResearchQuestionActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                ResearchQuestionActivities.fail,
                args=[request, QUESTION_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ResearchQuestionReport(
            question_id=request.question_id, status=step.status, reason=step.reason
        )


# A person waits for the answer: short waits between attempts (the activity sets its own
# while the model is unavailable, and fails the reply on the last one).
TURN_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=TURN_ATTEMPTS,
)
TURN_FAILED = "turn_failed"


@workflow.defn(name="AssistantTurn")
class AssistantTurnWorkflow:
    """Answers one person's message in the assistant (assistant_turn.py), started by the
    outbox relay under ``request.workflow_id``: the assistant reads with its tools and
    answers; code checks the reply before the person sees it. A step that fails fails the
    reply with a plain reason, so the person can write again."""

    @workflow.run
    async def run(self, request: AssistantTurnRunRequest) -> AssistantTurnReport:
        try:
            step: AssistantTurnStep = await workflow.execute_activity_method(
                AssistantActivities.run_turn,
                request,
                task_queue=sibling(workflow.info().task_queue, "agents"),
                # A tool loop makes up to 12 model calls.
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=timedelta(seconds=request.heartbeat_seconds),
                retry_policy=TURN_RETRY,
            )
        except ActivityError:
            step = await workflow.execute_activity_method(
                AssistantTurnActivities.fail,
                args=[request, TURN_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return AssistantTurnReport(
            message_id=request.message_id, status=step.status, reason=step.reason
        )


SUGGESTION_FAILED = "The opportunity workflow failed. Ask for suggestions again."


@workflow.defn(name="OpportunitySuggestion")
class OpportunitySuggestionWorkflow:
    """Suggests opportunities for one person's request (opportunity_suggestion.py, backlog
    3.3.3), started by the outbox relay under ``request.workflow_id``: the opportunity
    analyst turns the brand's findings into candidates, which wait on the request for people.
    A step that fails fails the request, so a person can ask again."""

    @workflow.run
    async def run(self, request: OpportunitySuggestionRunRequest) -> OpportunitySuggestionReport:
        try:
            step: OpportunitySuggestionStep = await workflow.execute_activity_method(
                OpportunitySuggestionActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "analyse" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    OpportunitySuggestionActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                OpportunitySuggestionActivities.fail,
                args=[request, SUGGESTION_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return OpportunitySuggestionReport(
            suggestion_id=request.suggestion_id, status=step.status, reason=step.reason
        )


KIT_FAILED = "Planning the month failed. Please ask again."


@workflow.defn(name="MonthKit")
class MonthKitWorkflow:
    """Plans a month in one go (month_kit.py, backlog 3.4.4), started by the outbox relay
    under ``request.workflow_id``: the kit's idea request runs as an ``OpportunitySuggestion``,
    the CMO strategist drafts a strategy, and the kit's plan runs as a ``MonthlyPlan``, each
    under its own rules. A part that fails never stops the parts after it; the kit ends ready
    for one approval, or failed when nothing waits."""

    @workflow.run
    async def run(self, request: MonthKitRunRequest) -> MonthKitReport:
        try:
            step = await self._step(MonthKitActivities.prepare, request)
            if step.status == "working":
                if step.suggestion_id is not None:
                    ideas = OpportunitySuggestionRunRequest(
                        org_id=request.org_id, suggestion_id=step.suggestion_id
                    )
                    with contextlib.suppress(ChildWorkflowError):
                        await workflow.execute_child_workflow(
                            OpportunitySuggestionWorkflow.run, ideas, id=ideas.workflow_id
                        )
                step = await self._step(MonthKitActivities.strategy, request)
                if step.task_id is not None:
                    with contextlib.suppress(ChildWorkflowError):
                        await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    MonthKitActivities.calendar,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
                if step.plan_id is not None:
                    plan = MonthlyPlanRunRequest(org_id=request.org_id, plan_id=step.plan_id)
                    with contextlib.suppress(ChildWorkflowError):
                        await workflow.execute_child_workflow(
                            MonthlyPlanWorkflow.run, plan, id=plan.workflow_id
                        )
                step = await self._step(MonthKitActivities.finish, request)
        except ActivityError:
            step = await workflow.execute_activity_method(
                MonthKitActivities.fail,
                args=[request, KIT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return MonthKitReport(kit_id=request.kit_id, status=step.status, reason=step.reason)

    @staticmethod
    async def _step(
        activity: Callable[[MonthKitActivities, MonthKitRunRequest], Awaitable[MonthKitStep]],
        request: MonthKitRunRequest,
    ) -> MonthKitStep:
        step: MonthKitStep = await workflow.execute_activity_method(
            activity, request, start_to_close_timeout=DB_TIMEOUT, retry_policy=DB_RETRY
        )
        return step


NOTES_FAILED = "The notes workflow failed. Ask the AI again."


@workflow.defn(name="DraftNotes")
class DraftNotesWorkflow:
    """Has the note editor handle the open notes of one ask (draft_notes.py, backlog R.1.3),
    started by the outbox relay under ``request.workflow_id``: its changes become a new
    version sent for checks, its replies stay on the notes. A step that fails fails the
    ask, so a person can ask again."""

    @workflow.run
    async def run(self, request: DraftNotesRunRequest) -> DraftNotesReport:
        try:
            step: DraftNotesStep = await workflow.execute_activity_method(
                DraftNotesActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "edit" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    DraftNotesActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                DraftNotesActivities.fail,
                args=[request, NOTES_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return DraftNotesReport(run_id=request.run_id, status=step.status, reason=step.reason)


QA_TEAM_FAILED = "The QA team workflow failed. Ask the QA team again."
# The reviewers of the QA team, and one over.
QA_TEAM_STEPS = 3


@workflow.defn(name="QaTeam")
class QaTeamWorkflow:
    """Has the QA team review one draft version (qa_team.py, backlog Q.1.3), started by the
    outbox relay under ``request.workflow_id``: the checks run again, then each reviewer
    reads it in turn and its verdict is kept as an AI review. The version waits for people;
    nothing changes it. A step that fails fails the run, so a person can ask again."""

    @workflow.run
    async def run(self, request: QaTeamRunRequest) -> QaTeamReport:
        try:
            step: QaTeamStep = await workflow.execute_activity_method(
                QaTeamActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            for _ in range(QA_TEAM_STEPS):
                if step.next == "done" or step.task_id is None:
                    break
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    QaTeamActivities.reviewed,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            if step.next != "done":
                raise ApplicationError("the QA team took too many steps")
        except (ActivityError, ChildWorkflowError, ApplicationError):
            step = await workflow.execute_activity_method(
                QaTeamActivities.fail,
                args=[request, QA_TEAM_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return QaTeamReport(run_id=request.run_id, status=step.status, reason=step.reason)


TRANSLATION_FAILED = "The translation workflow failed. Ask the AI again."


@workflow.defn(name="TranslationDraft")
class TranslationDraftWorkflow:
    """Has the translator draft one language version (translation_draft.py, backlog L.4),
    started by the outbox relay under ``request.workflow_id``: its text becomes a version in
    the run's name, checked like any other. A step that fails fails the ask, so a person can
    ask again."""

    @workflow.run
    async def run(self, request: TranslationDraftRequest) -> TranslationDraftReport:
        try:
            step: TranslationDraftStep = await workflow.execute_activity_method(
                TranslationDraftActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "translate" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    TranslationDraftActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                TranslationDraftActivities.fail,
                args=[request, TRANSLATION_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return TranslationDraftReport(run_id=request.run_id, status=step.status, reason=step.reason)


TRIAGE_FAILED = "The comment sorting workflow failed. Ask for suggestions again."


@workflow.defn(name="CommunityTriage")
class CommunityTriageWorkflow:
    """Sorts one person's batch of new comments (community_triage.py, backlog 5.6.1 part 2),
    started by the outbox relay under ``request.workflow_id``: the community manager suggests
    categories and replies, which people change and send. A step that fails fails the
    request, so a person can ask again."""

    @workflow.run
    async def run(self, request: CommunityTriageRequest) -> CommunityTriageReport:
        try:
            step: CommunityTriageStep = await workflow.execute_activity_method(
                CommunityTriageActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "sort" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    CommunityTriageActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                CommunityTriageActivities.fail,
                args=[request, TRIAGE_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return CommunityTriageReport(
            triage_id=request.triage_id, status=step.status, reason=step.reason
        )


ASSISTANT_FAILED = "The sales assistant's workflow failed: the message waits for a person."


@workflow.defn(name="SalesAssistant")
class SalesAssistantWorkflow:
    """Answers one customer message on WhatsApp (sales_assistant.py, backlog S.1.2), started
    by the outbox relay under ``request.workflow_id``: the assistant answers from the
    catalog, and code decides whether a person answers instead, the answer waits as a draft,
    or a reply is asked of the Action Gateway. A step that fails leaves the message in the
    inbox for a person."""

    @workflow.run
    async def run(self, request: SalesAssistantRequest) -> SalesAssistantReport:
        try:
            step: SalesAssistantStep = await workflow.execute_activity_method(
                SalesAssistantActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "answer" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    SalesAssistantActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                SalesAssistantActivities.fail,
                args=[request, ASSISTANT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return SalesAssistantReport(
            answer_id=request.answer_id, status=step.status, reason=step.reason
        )


SEO_FAILED = "The SEO proposal workflow failed. Ask for proposals again."


@workflow.defn(name="SeoSuggestion")
class SeoSuggestionWorkflow:
    """Proposes titles and descriptions for a site's pages (seo_suggestion.py, backlog
    6.3.4), started by the outbox relay under ``request.workflow_id``: the SEO strategist
    reads the evidence kept when the person asked, and each proposal waits for a person to
    accept it into a site change draft. A step that fails fails the request, so a person can
    ask again."""

    @workflow.run
    async def run(self, request: SeoSuggestionRequest) -> SeoSuggestionReport:
        try:
            step: SeoSuggestionStep = await workflow.execute_activity_method(
                SeoSuggestionActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "propose" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    SeoSuggestionActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                SeoSuggestionActivities.fail,
                args=[request, SEO_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return SeoSuggestionReport(
            suggestion_id=request.suggestion_id, status=step.status, reason=step.reason
        )


AD_REVIEW_FAILED = "The paid media review workflow failed. Ask the agent again."


@workflow.defn(name="AdReview")
class AdReviewWorkflow:
    """Proposes decisions about a brand's running campaigns (ad_review.py, backlog 7.4.4),
    started by the outbox relay under ``request.workflow_id``: the paid media agent reads
    their spend, KPIs, decisions and budgets with its tools, and each proposal waits for a
    person to approve or reject it. A step that fails fails the review, so a person can ask
    again."""

    @workflow.run
    async def run(self, request: AdReviewRequest) -> AdReviewReport:
        try:
            step: AdReviewStep = await workflow.execute_activity_method(
                AdReviewActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "propose" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    AdReviewActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                AdReviewActivities.fail,
                args=[request, AD_REVIEW_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return AdReviewReport(review_id=request.review_id, status=step.status, reason=step.reason)


PROFILE_DRAFT_FAILED = "The guideline drafting workflow failed. Ask again."


@workflow.defn(name="ProfileDraft")
class ProfileDraftWorkflow:
    """Drafts guideline proposals from a read of the brand's own site (profile_draft.py,
    backlog 3.2.1), started by the outbox relay under ``request.workflow_id``: the brand
    profiler reads the pages and its proposals wait on the Guidelines page for people. A
    step that fails fails the request, so a person can ask again."""

    @workflow.run
    async def run(self, request: ProfileDraftRunRequest) -> ProfileDraftReport:
        try:
            step: ProfileDraftStep = await workflow.execute_activity_method(
                ProfileDraftActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "draft" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    ProfileDraftActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                ProfileDraftActivities.fail,
                args=[request, PROFILE_DRAFT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ProfileDraftReport(draft_id=request.draft_id, status=step.status, reason=step.reason)


BUSINESS_DRAFT_FAILED = "The setup answers workflow failed; setup keeps what code read."


@workflow.defn(name="BusinessDraft")
class BusinessDraftWorkflow:
    """Writes a new business's setup answers from a read of its own site (business_draft.py),
    started by the outbox relay under ``request.workflow_id``: the business profiler reads the
    pages and setup shows its answers for the person to edit. A step that fails fails the
    request; setup then keeps the answers code read."""

    @workflow.run
    async def run(self, request: BusinessDraftRunRequest) -> ProfileDraftReport:
        try:
            step: ProfileDraftStep = await workflow.execute_activity_method(
                BusinessDraftActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "draft" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    BusinessDraftActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                BusinessDraftActivities.fail,
                args=[request, BUSINESS_DRAFT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ProfileDraftReport(draft_id=request.draft_id, status=step.status, reason=step.reason)


PROMPT_REFINEMENT_FAILED = "The prompt writer's workflow failed; press Refine again."


@workflow.defn(name="PromptRefinement")
class PromptRefinementWorkflow:
    """Has the prompt writer rewrite a person's words as an instruction for the AI
    (prompt_refinement.py), started by the outbox relay under ``request.workflow_id``. A step
    that fails fails the run; the text box then lets the person press Refine again."""

    @workflow.run
    async def run(self, request: PromptRefinementRunRequest) -> ProfileDraftReport:
        try:
            step: ProfileDraftStep = await workflow.execute_activity_method(
                PromptRefinementActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "draft" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    PromptRefinementActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                PromptRefinementActivities.fail,
                args=[request, PROMPT_REFINEMENT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ProfileDraftReport(
            draft_id=request.refinement_id, status=step.status, reason=step.reason
        )


TREND_SCOUT_FAILED = "The trend scout workflow failed; ask again in a minute."


@workflow.defn(name="TrendScout")
class TrendScoutWorkflow:
    """Asks the trend scout for the big events and viral trends ahead (trend_scout.py),
    started by the outbox relay under ``request.workflow_id``. A step that fails fails the
    run; the Studio then lets a person ask again."""

    @workflow.run
    async def run(self, request: TrendScoutRunRequest) -> ProfileDraftReport:
        try:
            step: ProfileDraftStep = await workflow.execute_activity_method(
                TrendScoutActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "draft" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    TrendScoutActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                TrendScoutActivities.fail,
                args=[request, TREND_SCOUT_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ProfileDraftReport(draft_id=request.scout_id, status=step.status, reason=step.reason)


VIDEO_DIRECTOR_FAILED = "The AI director could not plan the video; write the plan or ask again."


@workflow.defn(name="VideoDirector")
class VideoDirectorWorkflow:
    """Asks the AI director to plan a video (video_director.py), started by the outbox relay
    under ``request.workflow_id``. A step that fails leaves the placeholder plan and says
    why, so the person can write the plan or ask again."""

    @workflow.run
    async def run(self, request: VideoDirectorRunRequest) -> ProfileDraftReport:
        try:
            step: ProfileDraftStep = await workflow.execute_activity_method(
                VideoDirectorActivities.prepare,
                request,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if step.next == "draft" and step.task_id is not None:
                await _agent_task(request.org_id, step.task_id)
                step = await workflow.execute_activity_method(
                    VideoDirectorActivities.record,
                    args=[request, step.task_id],
                    start_to_close_timeout=DB_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
        except (ActivityError, ChildWorkflowError):
            step = await workflow.execute_activity_method(
                VideoDirectorActivities.fail,
                args=[request, VIDEO_DIRECTOR_FAILED],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=CLOSE_RETRY,
            )
        return ProfileDraftReport(
            draft_id=request.project_id, status=step.status, reason=step.reason
        )


# A purge reads and deletes every table once; a crashed worker is noticed by its heartbeats.
PURGE_TIMEOUT = timedelta(hours=2)
PURGE_HEARTBEAT = timedelta(minutes=2)
PURGE_ATTEMPTS = 10
# When the worker's clock says the purge is not due yet although the workflow's timer fired.
PURGE_NOT_DUE_WAIT = timedelta(minutes=1)


@workflow.defn(name="OrgDeletion")
class OrgDeletionWorkflow:
    """Purges an organization's data once its deletion is due (backlog 1.7.2). The outbox
    relay starts it under ``request.workflow_id`` when an owner schedules the deletion, and
    signals it when one cancels. Postgres holds the decision: the workflow rereads it after
    every signal and at least daily, and the purge activity checks again, under a row lock,
    that the deletion is due and not cancelled before it deletes anything."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=DELETION_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    @workflow.run
    async def run(self, request: OrgDeletionRequest) -> OrgDeletionReport:
        recheck = timedelta(seconds=request.recheck_seconds)
        while True:
            # Cleared before reading, so a signal that arrives during the read is kept.
            self._nudged = False
            check: OrgDeletionCheck = await workflow.execute_activity_method(
                DeletionActivities.check,
                args=[request.org_id, request.deletion_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if check.status in ("cancelled", "purged"):
                return OrgDeletionReport(status=check.status)
            left = check.purge_after - workflow.now()
            if check.status == "scheduled" and left > timedelta(0):
                with contextlib.suppress(asyncio.TimeoutError):
                    await workflow.wait_condition(lambda: self._nudged, timeout=min(left, recheck))
                continue
            report: OrgDeletionReport = await workflow.execute_activity_method(
                DeletionActivities.purge,
                request,
                start_to_close_timeout=PURGE_TIMEOUT,
                heartbeat_timeout=PURGE_HEARTBEAT,
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=request.retry_seconds),
                    backoff_coefficient=2.0,
                    maximum_interval=timedelta(hours=1),
                    maximum_attempts=PURGE_ATTEMPTS,
                    non_retryable_error_types=["purge_setup"],
                ),
            )
            if report.status in ("purged", "cancelled"):
                return report
            await workflow.sleep(PURGE_NOT_DUE_WAIT)


AUDIT_VERIFY_TIMEOUT = timedelta(hours=1)
AUDIT_VERIFY_HEARTBEAT = timedelta(minutes=2)
# By name in the schedule: mypy cannot check ScheduleActionStartWorkflow's overloads with a
# run method and then loses the types of get_workflow_handle_for calls elsewhere.
AUDIT_VERIFY_WORKFLOW = "AuditChainVerify"


@workflow.defn(name=AUDIT_VERIFY_WORKFLOW)
class AuditChainVerifyWorkflow:
    """Checks every organization's audit hash chain (backlog 1.2.6). A Temporal schedule
    (``mos.cli schedules-bootstrap``) starts it every ``audit_verify_interval_hours``. A
    broken chain fails the run, so it shows as failed in Temporal and the worker logs an
    error per organization."""

    @workflow.run
    async def run(self) -> AuditVerifyReport:
        report: AuditVerifyReport = await workflow.execute_activity_method(
            AuditActivities.verify,
            start_to_close_timeout=AUDIT_VERIFY_TIMEOUT,
            heartbeat_timeout=AUDIT_VERIFY_HEARTBEAT,
            retry_policy=RetryPolicy(
                maximum_attempts=3, non_retryable_error_types=["auditor_setup"]
            ),
        )
        if report.broken:
            raise ApplicationError(
                f"audit chain broken in {len(report.broken)} organization(s)",
                report,
                type="audit_chain_broken",
                non_retryable=True,
            )
        return report


AUDIT_RETENTION_TIMEOUT = timedelta(hours=1)
AUDIT_RETENTION_WORKFLOW = "AuditRetention"


@workflow.defn(name=AUDIT_RETENTION_WORKFLOW)
class AuditRetentionWorkflow:
    """Removes the audit log, deletion requests and tombstone of organizations purged more
    than ten years ago (DATABASE_SCHEMA.md §5). A Temporal schedule starts it daily; the
    database decides which organizations are due, so a run too early removes nothing."""

    @workflow.run
    async def run(self) -> RetentionReport:
        report: RetentionReport = await workflow.execute_activity_method(
            DeletionActivities.expire_retention,
            start_to_close_timeout=AUDIT_RETENTION_TIMEOUT,
            heartbeat_timeout=AUDIT_VERIFY_HEARTBEAT,
            retry_policy=RetryPolicy(maximum_attempts=3, non_retryable_error_types=["purge_setup"]),
        )
        return report


SCHEDULED_TASKS_WORKFLOW = "ScheduledTasks"
SCHEDULED_RUN_TIMEOUT = timedelta(minutes=5)


@workflow.defn(name=SCHEDULED_TASKS_WORKFLOW)
class ScheduledTasksWorkflow:
    """Runs the scheduled tasks that are due (``mos.scheduled_tasks``). A Temporal schedule
    starts it every ``scheduled_tasks_interval_minutes``; a run still going when the next is
    due makes the next one skip. Per organization with tasks due it claims them (one run row
    per task and due time, unique, so a run happens once), then runs each claimed run once as
    the person who made the task. A run whose step keeps failing is recorded as failed and
    the task runs again at its next time."""

    @workflow.run
    async def run(self) -> ScheduledTasksReport:
        due: DueOrganizations = await workflow.execute_activity_method(
            ScheduledTaskActivities.due,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        report = ScheduledTasksReport(organizations=len(due.org_ids))
        for org_id in due.org_ids:
            claimed: ClaimedRuns = await workflow.execute_activity_method(
                ScheduledTaskActivities.claim,
                org_id,
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            for run_id in claimed.run_ids:
                try:
                    done: ScheduledRunReport = await workflow.execute_activity_method(
                        ScheduledTaskActivities.run,
                        args=[org_id, run_id],
                        start_to_close_timeout=SCHEDULED_RUN_TIMEOUT,
                        retry_policy=DB_RETRY,
                    )
                except ActivityError:
                    done = await workflow.execute_activity_method(
                        ScheduledTaskActivities.fail,
                        args=[org_id, run_id],
                        start_to_close_timeout=DB_TIMEOUT,
                        retry_policy=CLOSE_RETRY,
                    )
                report.runs += 1
                if done.status == "succeeded":
                    report.succeeded += 1
                elif done.status == "skipped":
                    report.skipped += 1
                else:
                    report.failed += 1
        return report


RECOVERY_WORKFLOW = "BookingRecovery"
RECOVERY_ROUND_TIMEOUT = timedelta(minutes=5)


@workflow.defn(name=RECOVERY_WORKFLOW)
class RecoveryWorkflow:
    """Sends the booking follow-ups that are due (``mos.recovery.sending``). A Temporal
    schedule starts it every ``recovery_interval_minutes``; a run still going when the next
    is due makes the next one skip. Per organization with an active rule it runs one round
    in the connectors pool: settle what was sent, plan what is new, and ask the Action
    Gateway to send what is due. A round that keeps failing is counted and tried again at
    the next look."""

    @workflow.run
    async def run(self) -> RecoveryReport:
        due: DueOrganizations = await workflow.execute_activity_method(
            RecoveryActivities.due,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        connectors = sibling(workflow.info().task_queue, "connectors")
        report = RecoveryReport(organizations=len(due.org_ids))
        for org_id in due.org_ids:
            try:
                done: RecoveryRound = await workflow.execute_activity_method(
                    RecoveryActivities.round,
                    org_id,
                    task_queue=connectors,
                    start_to_close_timeout=RECOVERY_ROUND_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            except ActivityError:
                report.failed_rounds += 1
                continue
            report.rules += done.rules
            report.requested += done.requested
            report.sent += done.sent
        return report


GAVE_UP = "gave_up"


async def _gave_up(kind: str, org_id: UUID, item_id: UUID) -> None:
    await workflow.execute_activity_method(
        GaveUpActivities.record,
        args=[kind, org_id, item_id],
        start_to_close_timeout=DB_TIMEOUT,
        retry_policy=CLOSE_RETRY,
    )


# A publish attempt calls the platform once; Temporal retries only what failed before the
# connector worker step recorded anything (the engine makes retries safe either way).
PUBLISH_TIMEOUT = timedelta(minutes=5)
PUBLISH_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=10),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    # About three hours, like DB_RETRY: every attempt reads what an earlier one began before
    # it sends (t5-02), so retrying through an outage never sends twice.
    maximum_attempts=40,
    non_retryable_error_types=["publish_setup"],
)


# A round that pauses campaigns to stop spending: money keeps going out while it waits, so
# it never gives up on an outage (t5-01); pausing again is harmless.
STOP_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=10),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,
    non_retryable_error_types=["publish_setup"],
)


@workflow.defn(name="Publish")
class PublishWorkflow:
    """Publishes one publication at its time (backlog 5.3.2). The outbox relay starts it
    under ``request.workflow_id`` when a publication is scheduled by API and signals it when
    the publication is rescheduled or cancelled. Postgres holds the state: the workflow
    reads it after every signal and every wait, and the engine checks it again under a row
    lock before each attempt (``mos.publishing.engine``). It ends when the publication is
    published, failed, held, cancelled, or unknown after the last attempt."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=PUBLICATION_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: PublishRequest) -> PublishReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        attempts = 0
        for _ in range(request.rounds_per_run):
            # Cleared before reading, so a signal that arrives during the read is kept.
            self._nudged = False
            state: PublicationState = await workflow.execute_activity_method(
                PublishCheckActivities.check,
                args=[request.org_id, request.publication_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return PublishReport(status=state.status, attempts=attempts)
            due = state.scheduled_at is None or state.scheduled_at <= workflow.now()
            if not due and state.status != "awaiting_approval":
                assert state.scheduled_at is not None  # noqa: S101 (not due)
                left = (state.scheduled_at - workflow.now()).total_seconds()
                await self._wait(min(left, request.recheck_seconds))
                continue
            state = await workflow.execute_activity_method(
                PublishActivities.attempt,
                args=[request.org_id, request.publication_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            attempts += 1
            if state.final:
                return PublishReport(status=state.status, attempts=attempts)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="Reply")
class ReplyWorkflow:
    """Sends one reply to a comment (backlog 5.6.2). The outbox relay starts it under
    ``request.workflow_id`` when a person asks for the reply. Postgres holds the state; the
    engine checks it again under a row lock before each attempt (``mos.community.replies``).
    It ends when the reply is sent, failed, or unknown after the last attempt."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=REPLY_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: ReplyRequest) -> ReplyReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("reply", request.org_id, request.reply_id)
            return ReplyReport(status=GAVE_UP)

    async def _rounds(self, request: ReplyRequest) -> ReplyReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ReplyState = await workflow.execute_activity_method(
                ReplyCheckActivities.check,
                args=[request.org_id, request.reply_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                ReplyActivities.attempt,
                args=[request.org_id, request.reply_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="CrmSync")
class CrmSyncWorkflow:
    """Writes one sync of scored leads to a CRM (growth backlog EG.5). The outbox relay
    starts it under ``request.workflow_id`` when a person asks; Postgres holds the state and
    ``mos.leads.crm`` checks it again under a row lock before each attempt. It ends when the
    sync is done, partial, failed, or unknown after the last attempt."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=CRM_SYNC_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: CrmSyncRequest) -> ReplyReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ReplyState = await workflow.execute_activity_method(
                CrmSyncCheckActivities.check,
                args=[request.org_id, request.sync_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                CrmSyncActivities.attempt,
                args=[request.org_id, request.sync_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="ReviewReply")
class ReviewReplyWorkflow:
    """Sends one reply to a review (growth backlog G.2.4). The outbox relay starts it under
    ``request.workflow_id`` when a person asks for the reply; Postgres holds the state and the
    engine checks it again under a row lock before each attempt (``mos.reputation.replies``).
    It ends when the reply is sent, failed, or unknown after the last attempt."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=REVIEW_REPLY_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: ReviewReplyRequest) -> ReplyReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("review_reply", request.org_id, request.reply_id)
            return ReplyReport(status=GAVE_UP)

    async def _rounds(self, request: ReviewReplyRequest) -> ReplyReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ReplyState = await workflow.execute_activity_method(
                ReviewReplyCheckActivities.check,
                args=[request.org_id, request.reply_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                ReviewReplyActivities.attempt,
                args=[request.org_id, request.reply_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="ListingUpdate")
class ListingUpdateWorkflow:
    """Sends one change to the brand's business listing: an offer or an update post, opening
    hours or a photo. The outbox relay starts it under ``request.workflow_id`` when a person
    asks for the change; Postgres holds the state and the engine checks it again under a row
    lock before each attempt (``mos.listing.service``). It ends when the change is live,
    failed, or unknown after the last attempt."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=LISTING_UPDATE_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: ListingUpdateRequest) -> ReplyReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("listing_update", request.org_id, request.update_id)
            return ReplyReport(status=GAVE_UP)

    async def _rounds(self, request: ListingUpdateRequest) -> ReplyReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ReplyState = await workflow.execute_activity_method(
                ListingUpdateCheckActivities.check,
                args=[request.org_id, request.update_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                ListingUpdateActivities.attempt,
                args=[request.org_id, request.update_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ReplyReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="PublicationChange")
class PublicationChangeWorkflow:
    """Edits or deletes one published post (backlog 5.3.3). The outbox relay starts it under
    ``request.workflow_id`` when a person asks for the change. Postgres holds the state; the
    engine checks it again under a row lock before each attempt (``mos.publishing.changes``).
    It ends when the change is done or failed."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=CHANGE_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: PublicationChangeRequest) -> ChangeReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("publication_change", request.org_id, request.change_id)
            return ChangeReport(status=GAVE_UP)

    async def _rounds(self, request: PublicationChangeRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                ChangeCheckActivities.check,
                args=[request.org_id, request.change_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                ChangeActivities.attempt,
                args=[request.org_id, request.change_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="SiteChange")
class SiteChangeWorkflow:
    """Publishes one site change or its rollback (backlog 6.1.4). The outbox relay starts it
    under ``request.workflow_id`` when one is queued. Postgres holds the state; the engine
    checks it again under a row lock before each attempt (``mos.website.publishing``). It
    ends when the change is published or failed; a rollback queued because a change did not
    verify runs as its own workflow."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=SITE_CHANGE_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: SiteChangeRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                SiteChangeCheckActivities.check,
                args=[request.org_id, request.change_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                SiteChangeActivities.attempt,
                args=[request.org_id, request.change_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="EmailCampaign")
class EmailCampaignWorkflow:
    """Sends one email campaign in batches (backlog 6.5.3). The outbox relay starts it under
    ``request.workflow_id`` when a person asks to send a campaign. Postgres holds the state;
    each round sends at most one batch (``mos.email.sending``), and it waits while the
    gateway wants an approval, a pause holds the campaign or the provider limits the rate.
    It ends when the campaign is sent, failed or cancelled."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=EMAIL_CAMPAIGN_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: EmailCampaignRequest) -> ChangeReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("email_campaign", request.org_id, request.campaign_id)
            return ChangeReport(status=GAVE_UP)

    async def _rounds(self, request: EmailCampaignRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                EmailCampaignCheckActivities.check,
                args=[request.org_id, request.campaign_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                EmailCampaignActivities.batch,
                args=[request.org_id, request.campaign_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="EmailTestSend")
class EmailTestSendWorkflow:
    """Sends one test of a campaign's email to the person who asked. The outbox relay
    starts it under ``request.workflow_id``; it waits while the gateway wants an approval or
    a pause holds it, and ends once the test went, failed or may have gone."""

    @workflow.run
    async def run(self, request: EmailTestSendRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            state: ChangeState = await workflow.execute_activity_method(
                EmailTestSendCheckActivities.check,
                args=[request.org_id, request.test_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                EmailTestSendActivities.send,
                args=[request.org_id, request.test_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await workflow.sleep(max(state.retry_after_seconds * request.retry_scale, 1.0))
            else:
                await workflow.sleep(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="WhatsAppTemplate")
class WhatsAppTemplateWorkflow:
    """Submits one WhatsApp message template for Meta's review (backlog 6.6.1). The outbox
    relay starts it under ``request.workflow_id`` when a person asks to submit one. Postgres
    holds the state; the engine checks it again under a row lock before each attempt
    (``mos.whatsapp.templates``). It ends once Meta took the template (its review arrives
    with the account's sync) or it failed."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=WHATSAPP_TEMPLATE_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: WhatsAppTemplateRequest) -> ChangeReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("whatsapp_template", request.org_id, request.template_id)
            return ChangeReport(status=GAVE_UP)

    async def _rounds(self, request: WhatsAppTemplateRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                WhatsAppTemplateCheckActivities.check,
                args=[request.org_id, request.template_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                WhatsAppTemplateActivities.attempt,
                args=[request.org_id, request.template_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="WhatsAppBroadcast")
class WhatsAppBroadcastWorkflow:
    """Sends one WhatsApp broadcast in batches (backlog 6.6.2). The outbox relay starts it
    under ``request.workflow_id`` when a person asks to send a broadcast. Postgres holds the
    state; each round sends at most one batch (``mos.whatsapp.broadcasting``), and it waits
    while the gateway wants an approval, a pause holds it, the messaging limit has no room
    or the platform limits the rate. It ends when the broadcast is sent, failed or
    cancelled."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=WHATSAPP_BROADCAST_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: WhatsAppBroadcastRequest) -> ChangeReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("whatsapp_broadcast", request.org_id, request.broadcast_id)
            return ChangeReport(status=GAVE_UP)

    async def _rounds(self, request: WhatsAppBroadcastRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                WhatsAppBroadcastCheckActivities.check,
                args=[request.org_id, request.broadcast_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                WhatsAppBroadcastActivities.batch,
                args=[request.org_id, request.broadcast_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="AdCampaign")
class AdCampaignWorkflow:
    """Launches one paid campaign (backlog 7.4.2). The outbox relay starts it under
    ``request.workflow_id`` when a person asks to launch one. Postgres holds the state; the
    engine checks it again under a row lock before each attempt (``mos.ads.launch``): it
    waits for an approval, finds a lost answer in the ad account before anything is sent
    again, and ends once the platform's campaign read back active, or the launch stopped."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=AD_CAMPAIGN_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 1.0))

    @workflow.run
    async def run(self, request: AdCampaignRequest) -> ChangeReport:
        try:
            return await self._rounds(request)
        except ActivityError:
            # A long outage outlasted every retry: the item says so (t5-01).
            await _gave_up("ad_campaign", request.org_id, request.campaign_id)
            return ChangeReport(status=GAVE_UP)

    async def _rounds(self, request: AdCampaignRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                AdCampaignCheckActivities.check,
                args=[request.org_id, request.campaign_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                AdCampaignActivities.attempt,
                args=[request.org_id, request.campaign_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await self._wait(state.retry_after_seconds * request.retry_scale)
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="AdDecision")
class AdDecisionWorkflow:
    """Runs one decision about a running paid campaign, a pause or a resume (backlog
    7.4.3). The outbox relay starts it under ``request.workflow_id`` when a person decides
    one. Postgres holds the state; the engine checks it again under a row lock before each
    attempt (``mos.ads.decisions``). It waits for an approval, asks again after a lost
    answer (the worker reads the campaign first), and ends once the campaign reads back as
    decided, or the decision stopped. A decided approval wakes it (``ad_decision_changed``)
    rather than waiting for its next look."""

    def __init__(self) -> None:
        self._nudged = False

    @workflow.signal(name=AD_DECISION_CHANGED)
    def changed(self) -> None:
        self._nudged = True

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await workflow.wait_condition(lambda: self._nudged, timeout=max(seconds, 0.1))

    @workflow.run
    async def run(self, request: AdDecisionRequest) -> ChangeReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        for done in range(request.rounds_per_run):
            # Cleared before reading, so a signal that arrives during the read is kept.
            self._nudged = False
            state: ChangeState = await workflow.execute_activity_method(
                AdDecisionCheckActivities.check,
                args=[request.org_id, request.decision_id],
                start_to_close_timeout=DB_TIMEOUT,
                retry_policy=DB_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done)
            state = await workflow.execute_activity_method(
                AdDecisionActivities.attempt,
                args=[request.org_id, request.decision_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=PUBLISH_RETRY,
            )
            if state.final:
                return ChangeReport(status=state.status, attempts=done + 1)
            if state.retry_after_seconds is not None:
                await workflow.sleep(max(state.retry_after_seconds * request.retry_scale, 0.1))
            elif state.status == "awaiting_approval":
                await self._wait(request.approval_poll_seconds)
        workflow.continue_as_new(request)


@workflow.defn(name="AdOutcomes")
class AdOutcomesWorkflow:
    """Fills in the observed outcome of each paid campaign decision on an ad account whose
    days are over and whose numbers are settled (backlog 7.4.3). The outbox relay starts it
    under ``request.workflow_id`` when a sync recorded the account's spend."""

    @workflow.run
    async def run(self, request: AdOutcomesRequest) -> AdOutcomesReport:
        report: AdOutcomesReport = await workflow.execute_activity_method(
            AdOutcomesActivities.evaluate,
            args=[request.org_id, request.integration_account_id],
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        return report


@workflow.defn(name="SpendCheck")
class SpendCheckWorkflow:
    """Checks each day one read of an ad account recorded against what the product's
    reservations allowed, alerting once per day past the organization's threshold
    (backlog 7.5.1). The outbox relay starts it under ``request.workflow_id`` when a sync
    recorded the account's spend."""

    @workflow.run
    async def run(self, request: SpendCheckRequest) -> SpendCheckReport:
        args = [request.org_id, request.integration_account_id, request.sync_run_id]
        report: SpendCheckReport = await workflow.execute_activity_method(
            SpendCheckActivities.run,
            args=args,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        reached: int = await workflow.execute_activity_method(
            SpendCheckActivities.budgets,
            args=args,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        return report.model_copy(update={"reached": reached})


@workflow.defn(name="BudgetStop")
class BudgetStopWorkflow:
    """Pauses every active paid campaign under a hard budget its spend reached (backlog
    7.5.2). The outbox relay starts it under ``request.workflow_id`` on
    ``ads.budget_reached``. Each round asks the gateway, as the budget, for an ``ads.pause``
    per campaign not settled yet (``mos.ads.budget_stops``); it ends when every campaign
    under it is paused or failed, or the budget changed."""

    @workflow.run
    async def run(self, request: BudgetStopRequest) -> CampaignPauseReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        paused = 0
        for done in range(request.rounds_per_run):
            state: CampaignPauseRound = await workflow.execute_activity_method(
                BudgetStopActivities.round,
                args=[request.org_id, request.stop_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=STOP_RETRY,
            )
            paused += state.paused
            if state.pending == 0:
                return CampaignPauseReport(paused=paused, failed=state.failed, rounds=done + 1)
            await workflow.sleep(
                max((state.retry_after_seconds or 30.0) * request.retry_scale, 0.1)
            )
        workflow.continue_as_new(request)


@workflow.defn(name="CampaignPause")
class CampaignPauseWorkflow:
    """Pauses every active paid campaign under a pause on the ad platforms (backlog 7.8.1).
    The outbox relay starts it under ``request.workflow_id`` for a pause that also pauses
    the platform's campaigns. Each round asks the gateway, as the pause, for an
    ``ads.pause`` per campaign not settled yet (``mos.ads.pausing``); it ends when every
    campaign in scope is paused or failed, or the pause was released."""

    @workflow.run
    async def run(self, request: CampaignPauseRequest) -> CampaignPauseReport:
        connectors = sibling(workflow.info().task_queue, "connectors")
        paused = 0
        for done in range(request.rounds_per_run):
            state: CampaignPauseRound = await workflow.execute_activity_method(
                CampaignPauseActivities.round,
                args=[request.org_id, request.pause_id],
                task_queue=connectors,
                start_to_close_timeout=PUBLISH_TIMEOUT,
                retry_policy=STOP_RETRY,
            )
            paused += state.paused
            if state.pending == 0:
                return CampaignPauseReport(paused=paused, failed=state.failed, rounds=done + 1)
            await workflow.sleep(
                max((state.retry_after_seconds or 30.0) * request.retry_scale, 0.1)
            )
        workflow.continue_as_new(request)


ORDER_READINGS_WORKFLOW = "OrderReadings"
ORDER_READINGS_ROUND_TIMEOUT = timedelta(minutes=10)


@workflow.defn(name=ORDER_READINGS_WORKFLOW)
class OrderReadingsWorkflow:
    """Brings Results' daily readings of each brand's orders up to date
    (``mos.measurement.orders``). A Temporal schedule starts it every
    ``order_readings_interval_hours``; a run still going when the next is due makes the next
    one skip. One round per organization with recent orders; a round that fails is counted
    and done again at the next run, which writes only what changed."""

    @workflow.run
    async def run(self) -> OrderReadingsReport:
        due: DueOrganizations = await workflow.execute_activity_method(
            OrderReadingActivities.due,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        report = OrderReadingsReport(organizations=len(due.org_ids))
        for org_id in due.org_ids:
            try:
                done: OrderReadingsRound = await workflow.execute_activity_method(
                    OrderReadingActivities.round,
                    org_id,
                    start_to_close_timeout=ORDER_READINGS_ROUND_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            except ActivityError:
                report.failed_rounds += 1
                continue
            report.brands += done.brands
            report.written += done.written
        return report


LEAD_HUNTS_WORKFLOW = "LeadHunts"
LEAD_HUNTS_ROUND_TIMEOUT = timedelta(minutes=5)


@workflow.defn(name=LEAD_HUNTS_WORKFLOW)
class LeadHuntsWorkflow:
    """Lead Hunter by itself (``mos.leads.hunter``). A Temporal schedule starts it every
    ``lead_hunts_interval_minutes``; a run still going when the next is due makes the next
    one skip. One round per organization with new comments, messages or sign-ups or a
    follow-up due; a round that fails is counted and done again at the next run, which
    reads from where the last hunt stopped."""

    @workflow.run
    async def run(self) -> LeadHuntsReport:
        due: DueOrganizations = await workflow.execute_activity_method(
            LeadHuntActivities.due,
            start_to_close_timeout=DB_TIMEOUT,
            retry_policy=DB_RETRY,
        )
        report = LeadHuntsReport(organizations=len(due.org_ids))
        for org_id in due.org_ids:
            try:
                done: LeadHuntsRound = await workflow.execute_activity_method(
                    LeadHuntActivities.round,
                    org_id,
                    start_to_close_timeout=LEAD_HUNTS_ROUND_TIMEOUT,
                    retry_policy=DB_RETRY,
                )
            except ActivityError:
                report.failed_rounds += 1
                continue
            report.brands += done.brands
            report.found += done.found
            report.alerted += done.alerted
            report.readings += done.readings
        return report
