"""Activities: the IO of workflows. Each opens its own tenant session as the system actor
and calls the owning module's service, exactly as an API request would."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Final, Literal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio import activity
from temporalio.exceptions import ApplicationError

from mos.ads import budget_stops, spend_checks
from mos.ads import decisions as ad_decisions
from mos.ads import launch as ad_launch
from mos.ads import leads as ad_leads
from mos.ads import outcomes as ad_outcomes
from mos.ads import pausing as ad_pausing
from mos.audit import service as audit
from mos.commerce import api as commerce
from mos.commerce.models import CustomerOrder
from mos.community import first_hello as community_first_hello
from mos.community import replies
from mos.community import sales_assistant as whatsapp_inbox
from mos.community import service as community
from mos.community import whatsapp as community_whatsapp
from mos.competitors import service as competitor_watch
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import SyncWindow
from mos.connectors.search_console import PAGES as SEARCH_PAGES
from mos.connectors.search_console import QUERIES as SEARCH_QUERIES
from mos.connectors.search_console import QUERY_PAGES as SEARCH_QUERY_PAGES
from mos.core.config import get_settings
from mos.core.db import OrgContext, stepped_session, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.malware import Scanner
from mos.core.storage import ObjectStore
from mos.core.timezones import known_zone
from mos.data_rights import deletion, exports
from mos.data_rights.models import OrgDeletion
from mos.email import events as email_events
from mos.email import proofs as email_proofs
from mos.email import sending as email_sending
from mos.email.unsubscribe import MailConfig
from mos.governance import approvals
from mos.governance.models import Approval
from mos.integrations import credentials as sign_ins
from mos.integrations import inbox_reads
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.integrations.service import TokenConfig
from mos.leads import api as lead_signals
from mos.leads import crm as crm_syncs
from mos.leads import funnel as lead_funnel
from mos.leads import hunter as lead_hunter
from mos.listing import service as listing_updates
from mos.measurement import lead_readings
from mos.measurement import orders as order_readings
from mos.measurement import service as measurement
from mos.optimization import outcomes as optimization_outcomes
from mos.orchestration import (
    ad_review,
    adaptation_production,
    agent_tasks,
    assistant_turn,
    business_draft,
    community_triage,
    content_production,
    draft_notes,
    month_kit,
    monthly_plan,
    opportunity_suggestion,
    profile_draft,
    prompt_refinement,
    qa_team,
    research_question,
    sales_assistant,
    seo_suggestion,
    task_graph,
    translation_draft,
    trend_scout,
    video_director,
    weekly_review,
)
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import (
    AccountSyncRequest,
    AdaptationProductionRunRequest,
    AdaptationProductionStep,
    AdOutcomesReport,
    AdReviewRequest,
    AdReviewStep,
    AgentTaskReport,
    AgentTaskRequest,
    ApprovalOutcome,
    AssistantTurnRunRequest,
    AssistantTurnStep,
    AuditChainBreak,
    AuditVerifyReport,
    BrandScanReport,
    BrandScanRequest,
    BusinessDraftRunRequest,
    CampaignPauseRound,
    ChangeState,
    ClaimedRuns,
    CommunityTriageRequest,
    CommunityTriageStep,
    ContentProductionRunRequest,
    ContentProductionStep,
    DataExportReport,
    DataExportRequest,
    DraftNotesRunRequest,
    DraftNotesStep,
    DueOrganizations,
    FreshnessOutcome,
    GraphRequest,
    GraphStep,
    LeadHuntsRound,
    MonthKitRunRequest,
    MonthKitStep,
    MonthlyPlanRunRequest,
    MonthlyPlanStep,
    OpportunitySuggestionRunRequest,
    OpportunitySuggestionStep,
    OrderReadingsRound,
    OrgDeletionCheck,
    OrgDeletionReport,
    OrgDeletionRequest,
    ProfileDraftRunRequest,
    ProfileDraftStep,
    PromptRefinementRunRequest,
    PublicationState,
    QaTeamRunRequest,
    QaTeamStep,
    RadarReadReport,
    RadarReadRequest,
    RecoveryRound,
    ReplyState,
    ResearchQuestionRunRequest,
    ResearchQuestionStep,
    RetentionReport,
    ReviewPlan,
    ReviewRequest,
    SalesAssistantRequest,
    SalesAssistantStep,
    ScheduledRunReport,
    SeoSuggestionRequest,
    SeoSuggestionStep,
    SignInReleaseReport,
    SignInReleaseRequest,
    SiteAuditReport,
    SiteAuditRequest,
    SiteReadPlan,
    SiteReadReport,
    SiteReadRequest,
    SpendCheckReport,
    SyncPlan,
    SyncReport,
    SyncRequest,
    TranslationDraftRequest,
    TranslationDraftStep,
    TrendScoutRunRequest,
    VideoDirectorRunRequest,
    WebCaptureReport,
    WebCaptureRequest,
)
from mos.outbox.stream import stream_key
from mos.publishing import changes as post_changes
from mos.publishing import engine as publishing
from mos.radar import service as radar
from mos.recovery import sending as recovery_sending
from mos.reputation import replies as review_replies
from mos.reputation import service as reputation
from mos.research import brand_scan as brand_scans
from mos.research import capture as captures
from mos.research import query_pages, refreshes, scan_pictures, trends
from mos.research import site as sites
from mos.research.fetch import FetchUnavailableError, PageFetcher
from mos.review_asks import sending as review_ask_sending
from mos.scheduled_tasks import api as scheduled_tasks
from mos.tenancy.models import Brand
from mos.website import audit as site_audits
from mos.website import publishing as site_publishing
from mos.whatsapp import broadcasting as whatsapp_broadcasting
from mos.whatsapp import costs as whatsapp_costs
from mos.whatsapp import statuses as whatsapp_statuses
from mos.whatsapp import templates as whatsapp_templates

logger = logging.getLogger(__name__)

# Problems worth another attempt later; anything else would fail the same way again.
_RETRYABLE = {"rate_limited", "platform_unavailable"}
# Attempts at an agent task while the model is unavailable; the last one blocks the task.
AGENT_ATTEMPTS: Final = 5
# A person waits for an assistant turn: fewer attempts, and short waits between them.
TURN_ATTEMPTS: Final = 3
TURN_BACKOFF: Final = timedelta(seconds=5)


def agent_backoff(base: timedelta) -> Callable[[int], timedelta]:
    """Doubling waits between agent attempts, at most ten minutes."""
    return lambda attempt: min(base * 2 ** (attempt - 1), timedelta(minutes=10))


AGENT_BACKOFF: Final = agent_backoff(timedelta(seconds=30))


def as_application_error(problem: ProblemError) -> ApplicationError:
    """Rate limits retry after the wait the platform or our limiter asked for."""
    retry_after = None
    if isinstance(problem.detail, dict) and "retry_after_seconds" in problem.detail:
        retry_after = timedelta(seconds=float(problem.detail["retry_after_seconds"]))
    return ApplicationError(
        problem.title,
        {"status": problem.status, "detail": problem.detail},
        type=problem.code,
        non_retryable=problem.code not in _RETRYABLE,
        next_retry_delay=retry_after,
    )


async def sync_and_keep(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
    request: SyncRequest,
) -> SyncReport:
    """One window of one resource read into measurement, and what it carries kept where it
    belongs (comments, WhatsApp messages and statuses, reviews, templates…), as the system."""
    ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
    window = SyncWindow(request.window_start, request.window_end)
    try:
        async with tenant_session(ctx, maker) as session:
            row = await integrations.get_account(session, request.brand_id, request.account_id)
            outcome = await integrations.sync(
                session,
                ctx,
                store,
                row,
                resource=request.resource,
                window=window,
                limiter=limiter,
                credentials=credentials,
            )
            if outcome.ingest is not None and outcome.comments:
                await community.ingest(session, ctx, row, outcome.ingest.run.id, outcome.comments)
            if outcome.ingest is not None:
                await inbox_reads.note(session, ctx, row, request.resource, None)
            if outcome.ingest is not None and outcome.whatsapp_messages:
                await whatsapp_inbox.ingest(
                    session, ctx, row, outcome.ingest.run.id, outcome.whatsapp_messages
                )
                # After the ingest, which made each sender's contact.
                chats = await ad_leads.keep_chat_starts(
                    session, ctx, row, outcome.whatsapp_messages
                )
                await ad_leads.hand_over(session, ctx, chats, lead_signals.note_contact_signal)
            if outcome.ingest is not None and outcome.ad_leads:
                forms = await ad_leads.keep_form_leads(session, ctx, row, outcome.ad_leads)
                await ad_leads.hand_over(session, ctx, forms, lead_signals.note_contact_signal)
            if outcome.ingest is not None and outcome.whatsapp_statuses:
                await whatsapp_statuses.ingest(session, ctx, row, outcome.whatsapp_statuses)
            if outcome.ingest is not None and request.resource == SEARCH_QUERY_PAGES:
                await query_pages.detect_after_sync(
                    session, ctx, row.brand_id, outcome.ingest.run.data_source_id
                )
            if outcome.ingest is not None and request.resource == SEARCH_PAGES:
                await refreshes.detect_after_sync(
                    session, ctx, row.brand_id, outcome.ingest.run.data_source_id
                )
            if outcome.ingest is not None and request.resource == whatsapp_costs.MESSAGES:
                # Broadcasts whose last reserved day passed settle to what was charged.
                await whatsapp_costs.sweep(session, ctx, row.id)
            if outcome.ingest is not None and outcome.reviews:
                await reputation.ingest(session, ctx, row, outcome.ingest.run.id, outcome.reviews)
            if outcome.ingest is not None and request.resource == SEARCH_QUERIES:
                await trends.detect_after_sync(
                    session, ctx, row.brand_id, outcome.ingest.run.data_source_id
                )
            if outcome.ingest is not None and outcome.email_events:
                await email_events.ingest(session, ctx, row, outcome.email_events)
            if outcome.ingest is not None and outcome.whatsapp_templates is not None:
                await whatsapp_templates.mirror(session, ctx, row, outcome.whatsapp_templates)
    except ProblemError as problem:
        if problem.code == "sync_refused" and inbox_reads.watched(request.resource):
            # Inbox says it can't read this account's comments or messages, and why.
            async with tenant_session(ctx, maker) as session:
                row = await integrations.get_account(session, request.brand_id, request.account_id)
                await inbox_reads.note(session, ctx, row, request.resource, problem.title)
        raise as_application_error(problem) from None
    # Committed: the platform may drop what it handed over.
    await integrations.acknowledged(outcome)
    # The session committed first, so an expired sign-in is recorded before we fail.
    if outcome.problem is not None:
        if inbox_reads.watched(request.resource):
            async with tenant_session(ctx, maker) as session:
                row = await integrations.get_account(session, request.brand_id, request.account_id)
                await inbox_reads.note(session, ctx, row, request.resource, outcome.problem.title)
        raise as_application_error(outcome.problem)
    assert outcome.ingest is not None  # noqa: S101 (set when there is no problem)
    ingest = outcome.ingest
    return SyncReport(
        sync_run_id=ingest.run.id,
        created=ingest.created,
        written=ingest.written,
        unchanged=ingest.unchanged,
    )


async def read_whatsapp_messages(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
    org_id: UUID,
    target: tuple[UUID, UUID],
    what: str,
) -> None:
    """The number's customer messages up to now, read just before something goes to its
    customers, so a STOP sent since the last sync opts its sender out first. A failed read
    is logged and the caller goes on: consent and suppression are still read at send."""
    today = datetime.now(UTC).date()
    request = SyncRequest(
        org_id=org_id,
        brand_id=target[0],
        account_id=target[1],
        resource=whatsapp_costs.MESSAGES,
        # From yesterday: a message just after midnight UTC may be dated the day before.
        window_start=today - timedelta(days=1),
        window_end=today,
    )
    try:
        await sync_and_keep(maker, store, limiter, credentials, request)
    except ApplicationError as err:
        logger.warning("%s: messages not read first (%s)", what, err.type)


@dataclass
class SyncActivities:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    # Opens sign-ins for platforms that need one; the connectors pool only.
    credentials: CredentialAccess | None = None

    @activity.defn(name="integration_sync")
    async def sync(self, request: SyncRequest) -> SyncReport:
        return await sync_and_keep(self.maker, self.store, self.limiter, self.credentials, request)


@dataclass
class ReleaseActivities:
    """Connectors pool: the only place a sign-in can be opened to revoke its grant."""

    maker: async_sessionmaker[AsyncSession]
    credentials: CredentialAccess | None

    @activity.defn(name="integration_sign_in_release")
    async def release(self, request: SignInReleaseRequest) -> SignInReleaseReport:
        if self.credentials is None:
            raise ApplicationError(
                "sign-ins can be opened only in the connectors pool",
                type="credentials_unavailable",
                non_retryable=True,
            )
        ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
        async with tenant_session(ctx, self.maker) as session:
            outcome = await sign_ins.release(
                session,
                ctx,
                self.credentials,
                request.credential_id,
                action_request_id=request.action_request_id,
                give_up=request.give_up,
            )
        return SignInReleaseReport(outcome=outcome)


@dataclass
class AgentActivities:
    maker: async_sessionmaker[AsyncSession]
    services: AgentServices
    backoff: Callable[[int], timedelta] = AGENT_BACKOFF

    @activity.defn(name="agent_task")
    async def run_task(self, request: AgentTaskRequest) -> AgentTaskReport:
        """Claims the task in one transaction, then runs its agent and moves the task in
        another. Raises a retryable error while the model is unavailable."""
        ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
        info = activity.info()
        try:
            async with _heartbeats(info.heartbeat_timeout):
                async with tenant_session(ctx, self.maker) as session:
                    state = await agent_tasks.claim(session, ctx, request.task_id)
                if state != "in_progress":
                    return AgentTaskReport(task_state=state, task_id=request.task_id)
                # A worker killed here leaves the transaction uncommitted: Postgres rolls it
                # back, and the retry runs the agent again from a task still in_progress.
                async with tenant_session(ctx, self.maker) as session:
                    outcome = await agent_tasks.run(
                        session,
                        ctx,
                        self.services,
                        request.task_id,
                        final_attempt=info.attempt >= AGENT_ATTEMPTS,
                    )
        except ProblemError as problem:
            raise as_application_error(problem) from None
        attempt = info.attempt
        execution = outcome.execution
        if outcome.retry:
            raise ApplicationError(
                "the model is unavailable",
                {"execution_id": str(execution.id) if execution else None},
                type="model_unavailable",
                next_retry_delay=self.backoff(attempt),
            )
        return AgentTaskReport(
            task_state=outcome.task_state,
            task_id=request.task_id,
            execution_id=execution.id if execution else None,
            status=execution.status if execution else None,
            reason=execution.reason if execution else None,
        )


@dataclass
class AssistantActivities:
    """The assistant turn's agent step (assistant_turn.py), on the agents pool."""

    maker: async_sessionmaker[AsyncSession]
    services: AgentServices
    backoff: timedelta = TURN_BACKOFF

    @activity.defn(name="assistant_turn")
    async def run_turn(self, request: AssistantTurnRunRequest) -> AssistantTurnStep:
        """Runs the assistant and records its reply in one transaction. Raises a retryable
        error while the model is unavailable and an attempt is left."""
        ctx = _system(request.org_id)
        info = activity.info()
        try:
            async with (
                _heartbeats(info.heartbeat_timeout),
                tenant_session(ctx, self.maker) as session,
            ):
                step = await assistant_turn.run(
                    session,
                    ctx,
                    self.services,
                    request.message_id,
                    final_attempt=info.attempt >= TURN_ATTEMPTS,
                    now=datetime.now(UTC),
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None
        if step.retry:
            raise ApplicationError(
                "the model is unavailable", type="model_unavailable", next_retry_delay=self.backoff
            )
        return step


@dataclass
class AssistantTurnActivities:
    """The assistant turn's database step when the workflow fails (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="assistant_turn_fail")
    async def fail(self, request: AssistantTurnRunRequest, reason: str) -> AssistantTurnStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await assistant_turn.fail(
                session, ctx, request.message_id, reason, now=datetime.now(UTC)
            )


@dataclass
class ReviewActivities:
    """The weekly review's database steps (weekly_review.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="weekly_review_prepare")
    async def prepare(self, request: ReviewRequest) -> ReviewPlan:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await weekly_review.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="weekly_review_add_review")
    async def add_review(self, org_id: UUID, instance_id: UUID) -> UUID | None:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await weekly_review.add_review(session, ctx, instance_id)

    @activity.defn(name="weekly_review_apply_review")
    async def apply_review(self, org_id: UUID, instance_id: UUID) -> str | None:
        async with tenant_session(_system(org_id), self.maker) as session:
            return await weekly_review.apply_review(session, instance_id)

    @activity.defn(name="weekly_review_finish")
    async def finish(self, org_id: UUID, instance_id: UUID) -> str:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await weekly_review.finish(session, ctx, instance_id)


@dataclass
class MonthlyPlanActivities:
    """The monthly plan's database steps (monthly_plan.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="monthly_plan_prepare")
    async def prepare(self, request: MonthlyPlanRunRequest) -> MonthlyPlanStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await monthly_plan.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="monthly_plan_check")
    async def check(self, request: MonthlyPlanRunRequest, task_id: UUID) -> MonthlyPlanStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await monthly_plan.check(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="monthly_plan_decide")
    async def decide(
        self, request: MonthlyPlanRunRequest, review_task_id: UUID | None
    ) -> MonthlyPlanStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await monthly_plan.decide(session, ctx, request, review_task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="monthly_plan_fail")
    async def fail(self, request: MonthlyPlanRunRequest, reason: str) -> MonthlyPlanStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await monthly_plan.fail(session, ctx, request, reason)


@dataclass
class MonthKitActivities:
    """The month kit's database steps (month_kit.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="month_kit_prepare")
    async def prepare(self, request: MonthKitRunRequest) -> MonthKitStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await month_kit.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="month_kit_strategy")
    async def strategy(self, request: MonthKitRunRequest) -> MonthKitStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await month_kit.strategy(session, ctx, request)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="month_kit_calendar")
    async def calendar(self, request: MonthKitRunRequest, task_id: UUID | None) -> MonthKitStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await month_kit.calendar(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="month_kit_finish")
    async def finish(self, request: MonthKitRunRequest) -> MonthKitStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await month_kit.finish(session, ctx, request)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="month_kit_fail")
    async def fail(self, request: MonthKitRunRequest, reason: str) -> MonthKitStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await month_kit.fail(session, ctx, request, reason)


@dataclass
class ContentProductionActivities:
    """The content production's database steps (content_production.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="content_production_prepare")
    async def prepare(self, request: ContentProductionRunRequest) -> ContentProductionStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await content_production.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="content_production_written")
    async def written(
        self, request: ContentProductionRunRequest, task_id: UUID
    ) -> ContentProductionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await content_production.written(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="content_production_reviewed")
    async def reviewed(
        self, request: ContentProductionRunRequest, task_id: UUID
    ) -> ContentProductionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await content_production.reviewed(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="content_production_fail")
    async def fail(
        self, request: ContentProductionRunRequest, reason: str
    ) -> ContentProductionStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await content_production.fail(session, ctx, request, reason)


@dataclass
class AdaptationProductionActivities:
    """The adaptation production's database steps (adaptation_production.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="adaptation_production_prepare")
    async def prepare(self, request: AdaptationProductionRunRequest) -> AdaptationProductionStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await adaptation_production.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="adaptation_production_written")
    async def written(
        self, request: AdaptationProductionRunRequest, task_id: UUID
    ) -> AdaptationProductionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await adaptation_production.written(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="adaptation_production_reviewed")
    async def reviewed(
        self, request: AdaptationProductionRunRequest, task_id: UUID
    ) -> AdaptationProductionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await adaptation_production.reviewed(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="adaptation_production_fail")
    async def fail(
        self, request: AdaptationProductionRunRequest, reason: str
    ) -> AdaptationProductionStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await adaptation_production.fail(session, ctx, request, reason)


@dataclass
class ResearchQuestionActivities:
    """The research question's database steps (research_question.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="research_question_prepare")
    async def prepare(self, request: ResearchQuestionRunRequest) -> ResearchQuestionStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await research_question.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="research_question_record")
    async def record(
        self, request: ResearchQuestionRunRequest, task_id: UUID
    ) -> ResearchQuestionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await research_question.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="research_question_fail")
    async def fail(self, request: ResearchQuestionRunRequest, reason: str) -> ResearchQuestionStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await research_question.fail(session, ctx, request, reason)


@dataclass
class CommunityTriageActivities:
    """The community triage's database steps (community_triage.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="community_triage_prepare")
    async def prepare(self, request: CommunityTriageRequest) -> CommunityTriageStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await community_triage.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="community_triage_record")
    async def record(self, request: CommunityTriageRequest, task_id: UUID) -> CommunityTriageStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await community_triage.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="community_triage_fail")
    async def fail(self, request: CommunityTriageRequest, reason: str) -> CommunityTriageStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await community_triage.fail(session, ctx, request, reason)


@dataclass
class SalesAssistantActivities:
    """The WhatsApp sales assistant's database steps (sales_assistant.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="sales_assistant_prepare")
    async def prepare(self, request: SalesAssistantRequest) -> SalesAssistantStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await sales_assistant.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="sales_assistant_record")
    async def record(self, request: SalesAssistantRequest, task_id: UUID) -> SalesAssistantStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await sales_assistant.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="sales_assistant_fail")
    async def fail(self, request: SalesAssistantRequest, reason: str) -> SalesAssistantStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await sales_assistant.fail(session, ctx, request, reason)


@dataclass
class SeoSuggestionActivities:
    """The SEO suggestion's database steps (seo_suggestion.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="seo_suggestion_prepare")
    async def prepare(self, request: SeoSuggestionRequest) -> SeoSuggestionStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await seo_suggestion.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="seo_suggestion_record")
    async def record(self, request: SeoSuggestionRequest, task_id: UUID) -> SeoSuggestionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await seo_suggestion.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="seo_suggestion_fail")
    async def fail(self, request: SeoSuggestionRequest, reason: str) -> SeoSuggestionStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await seo_suggestion.fail(session, ctx, request, reason)


@dataclass
class AdReviewActivities:
    """The paid media review's database steps (ad_review.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="ad_review_prepare")
    async def prepare(self, request: AdReviewRequest) -> AdReviewStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await ad_review.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="ad_review_record")
    async def record(self, request: AdReviewRequest, task_id: UUID) -> AdReviewStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await ad_review.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="ad_review_fail")
    async def fail(self, request: AdReviewRequest, reason: str) -> AdReviewStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await ad_review.fail(session, ctx, request, reason)


@dataclass
class OpportunitySuggestionActivities:
    """The opportunity suggestion's database steps (opportunity_suggestion.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="opportunity_suggestion_prepare")
    async def prepare(self, request: OpportunitySuggestionRunRequest) -> OpportunitySuggestionStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await opportunity_suggestion.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="opportunity_suggestion_record")
    async def record(
        self, request: OpportunitySuggestionRunRequest, task_id: UUID
    ) -> OpportunitySuggestionStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await opportunity_suggestion.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="opportunity_suggestion_fail")
    async def fail(
        self, request: OpportunitySuggestionRunRequest, reason: str
    ) -> OpportunitySuggestionStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await opportunity_suggestion.fail(session, ctx, request, reason)


@dataclass
class DraftNotesActivities:
    """The opportunity suggestion's database steps (draft_notes.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="draft_notes_prepare")
    async def prepare(self, request: DraftNotesRunRequest) -> DraftNotesStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await draft_notes.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="draft_notes_record")
    async def record(self, request: DraftNotesRunRequest, task_id: UUID) -> DraftNotesStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await draft_notes.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="draft_notes_fail")
    async def fail(self, request: DraftNotesRunRequest, reason: str) -> DraftNotesStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await draft_notes.fail(session, ctx, request, reason)


@dataclass
class QaTeamActivities:
    """The QA team run's database steps (qa_team.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="qa_team_prepare")
    async def prepare(self, request: QaTeamRunRequest) -> QaTeamStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await qa_team.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="qa_team_reviewed")
    async def reviewed(self, request: QaTeamRunRequest, task_id: UUID) -> QaTeamStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await qa_team.reviewed(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="qa_team_fail")
    async def fail(self, request: QaTeamRunRequest, reason: str) -> QaTeamStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await qa_team.fail(session, ctx, request, reason)


@dataclass
class TranslationDraftActivities:
    """The translation draft's database steps (translation_draft.py), each its own
    transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="translation_draft_prepare")
    async def prepare(self, request: TranslationDraftRequest) -> TranslationDraftStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await translation_draft.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="translation_draft_record")
    async def record(self, request: TranslationDraftRequest, task_id: UUID) -> TranslationDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await translation_draft.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="translation_draft_fail")
    async def fail(self, request: TranslationDraftRequest, reason: str) -> TranslationDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await translation_draft.fail(session, ctx, request, reason)


@dataclass
class ProfileDraftActivities:
    """The profile draft's database steps (profile_draft.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="profile_draft_prepare")
    async def prepare(self, request: ProfileDraftRunRequest) -> ProfileDraftStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await profile_draft.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="profile_draft_record")
    async def record(self, request: ProfileDraftRunRequest, task_id: UUID) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await profile_draft.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="profile_draft_fail")
    async def fail(self, request: ProfileDraftRunRequest, reason: str) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await profile_draft.fail(session, ctx, request, reason)


@dataclass
class BusinessDraftActivities:
    """The business draft's database steps (business_draft.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="business_draft_prepare")
    async def prepare(self, request: BusinessDraftRunRequest) -> ProfileDraftStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await business_draft.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="business_draft_record")
    async def record(self, request: BusinessDraftRunRequest, task_id: UUID) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await business_draft.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="business_draft_fail")
    async def fail(self, request: BusinessDraftRunRequest, reason: str) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await business_draft.fail(session, ctx, request, reason)


@dataclass
class PromptRefinementActivities:
    """The prompt writer's database steps (prompt_refinement.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="prompt_refinement_prepare")
    async def prepare(self, request: PromptRefinementRunRequest) -> ProfileDraftStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await prompt_refinement.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="prompt_refinement_record")
    async def record(self, request: PromptRefinementRunRequest, task_id: UUID) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await prompt_refinement.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="prompt_refinement_fail")
    async def fail(self, request: PromptRefinementRunRequest, reason: str) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await prompt_refinement.fail(session, ctx, request, reason)


@dataclass
class TrendScoutActivities:
    """The trend scout's database steps (trend_scout.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="trend_scout_prepare")
    async def prepare(self, request: TrendScoutRunRequest) -> ProfileDraftStep:
        info = activity.info()
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await trend_scout.prepare(
                    session, ctx, request, f"{info.workflow_id}/{info.workflow_run_id}"
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="trend_scout_record")
    async def record(self, request: TrendScoutRunRequest, task_id: UUID) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await trend_scout.record(session, ctx, request, task_id)
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="trend_scout_fail")
    async def fail(self, request: TrendScoutRunRequest, reason: str) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await trend_scout.fail(session, ctx, request, reason)


@dataclass
class VideoDirectorActivities:
    """The video director's database steps (video_director.py), each its own transaction."""

    maker: async_sessionmaker[AsyncSession]

    @staticmethod
    def _run_ref() -> str:
        info = activity.info()
        return f"{info.workflow_id}/{info.workflow_run_id}"

    @activity.defn(name="video_director_prepare")
    async def prepare(self, request: VideoDirectorRunRequest) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await video_director.prepare(session, ctx, request, self._run_ref())
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="video_director_record")
    async def record(self, request: VideoDirectorRunRequest, task_id: UUID) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await video_director.record(session, ctx, request, task_id, self._run_ref())
        except ProblemError as problem:
            raise as_application_error(problem) from None

    @activity.defn(name="video_director_fail")
    async def fail(self, request: VideoDirectorRunRequest, reason: str) -> ProfileDraftStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await video_director.fail(session, ctx, request, reason, self._run_ref())


@dataclass
class GraphActivities:
    """One round of the task graph scheduler (task_graph.py), in one transaction."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="task_graph_step")
    async def step(self, request: GraphRequest) -> GraphStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                result = await task_graph.step(
                    session,
                    ctx,
                    request.instance_id,
                    spend_limit_nanos=request.spend_limit_nanos,
                    claim=True,
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None
        return GraphStep(
            ready=result.ready,
            waiting=result.waiting,
            cancelled=result.cancelled,
            spend_nanos=result.spend_nanos,
            halted=result.halted,
        )


@dataclass
class ApprovalActivities:
    """Reads and expires approvals for ``ApprovalWait`` (governance/approvals.py)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="approval_check")
    async def check(self, org_id: UUID, approval_id: UUID) -> ApprovalOutcome:
        async with tenant_session(_system(org_id), self.maker) as session:
            row = await session.get(Approval, approval_id)
            if row is None:
                raise as_application_error(not_found("approval"))
            return ApprovalOutcome(approval_id=row.id, status=row.status, expires_at=row.expires_at)

    @activity.defn(name="approval_expire")
    async def expire(self, org_id: UUID, approval_id: UUID, at: datetime) -> ApprovalOutcome:
        """Expires the approval as of ``at`` (the workflow's timer), unless a person decided
        first; the row is locked, so the two cannot both win."""
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            row = await approvals.expire(session, ctx, approval_id, now=at)
            if row is None:
                raise as_application_error(not_found("approval"))
            return ApprovalOutcome(approval_id=row.id, status=row.status, expires_at=row.expires_at)


@dataclass
class AccountSyncActivities:
    """Plans an account's scheduled syncs and reviews its source's freshness."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="account_sync_plan")
    async def plan(self, request: AccountSyncRequest) -> SyncPlan:
        today = datetime.now(UTC).date()
        async with tenant_session(_system(request.org_id), self.maker) as session:
            try:
                next_sync = await integrations.scheduled_sync(
                    session, request.brand_id, request.account_id, today
                )
            except ProblemError as problem:
                raise as_application_error(problem) from None
            # Comments are read every couple of minutes only while the brand has First Hello
            # on: an instant reply needs the comment first.
            fast = bool(next_sync.fast_resources) and await community_first_hello.is_on(
                session, request.brand_id
            )
        window = next_sync.window
        return SyncPlan(
            status=next_sync.status,
            active=next_sync.active,
            sync=next_sync.sync,
            resources=list(next_sync.resources),
            window_start=window.start if window else None,
            window_end=window.end if window else None,
            interval_seconds=request.interval_seconds or next_sync.interval_hours * 3600,
            data_source_id=next_sync.data_source_id,
            fast_resources=list(next_sync.fast_resources) if fast else [],
            fast_interval_seconds=request.fast_interval_seconds
            or get_settings().first_hello_read_seconds,
        )

    @activity.defn(name="source_freshness_review")
    async def review(self, org_id: UUID, source_id: UUID) -> FreshnessOutcome:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            try:
                found = await measurement.review_freshness(
                    session, ctx, source_id, datetime.now(UTC)
                )
            except ProblemError as problem:
                raise as_application_error(problem) from None
        return FreshnessOutcome(freshness=found.freshness.status, alert=found.alert)


@dataclass
class ExportActivities:
    """Builds organization data exports (mos.data_rights.exports)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore

    @activity.defn(name="data_export_build")
    async def build(self, request: DataExportRequest) -> DataExportReport:
        async with _heartbeats(activity.info().heartbeat_timeout):
            try:
                built = await exports.build(
                    self.maker, self.store, request.org_id, request.export_id, datetime.now(UTC)
                )
            except exports.ExportTooLargeError as err:
                raise ApplicationError(
                    f"The organization's data is {err}; exports this large are not supported yet.",
                    type="export_too_large",
                    non_retryable=True,
                ) from None
        return DataExportReport(
            export_id=request.export_id, status=built.status, tables=built.tables
        )

    @activity.defn(name="data_export_fail")
    async def fail(self, request: DataExportRequest, reason: str) -> DataExportReport:
        await exports.fail(self.maker, request.org_id, request.export_id, reason, datetime.now(UTC))
        return DataExportReport(export_id=request.export_id, status="failed")


@dataclass
class CaptureActivities:
    """Reads requested web pages into research (mos.research.capture). ``capture`` runs on
    the connectors pool, the only one with a page fetcher; ``fail`` only writes."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    fetcher: PageFetcher | None = None

    @activity.defn(name="research_capture")
    async def capture(self, request: WebCaptureRequest) -> WebCaptureReport:
        if self.fetcher is None:
            raise ApplicationError("this worker cannot fetch pages", type="capture_setup")
        try:
            done = await captures.capture(
                self.maker, self.store, self.fetcher, request.org_id, request.capture_id
            )
        except FetchUnavailableError as err:
            # Retried; the message is our own (a code and the host or status), safe to keep.
            raise ApplicationError(err.detail or err.code, type=err.code) from None
        except ProblemError as problem:
            raise as_application_error(problem) from None
        # A competitor page waiting for this capture is finished now, read or failed.
        await competitor_watch.settle_capture(
            self.maker, self.store, request.org_id, request.capture_id
        )
        return WebCaptureReport(
            capture_id=request.capture_id,
            status=done.status,
            reason=done.reason,
            source_id=done.source_id,
        )

    @activity.defn(name="research_capture_fail")
    async def fail(
        self, request: WebCaptureRequest, reason: str, detail: str | None
    ) -> WebCaptureReport:
        done = await captures.fail(self.maker, request.org_id, request.capture_id, reason, detail)
        await competitor_watch.settle_capture(
            self.maker, self.store, request.org_id, request.capture_id
        )
        return WebCaptureReport(
            capture_id=request.capture_id, status=done.status, reason=done.reason
        )


@dataclass
class SiteReadActivities:
    """Reads the brand's own website (mos.research.site). ``discover`` runs on the
    connectors pool, the only one with a page fetcher; ``finish`` and ``fail`` only write.
    The pages themselves are read by ``CaptureActivities``."""

    maker: async_sessionmaker[AsyncSession]
    fetcher: PageFetcher | None = None
    # Keeps the pages the sitemaps listed, for technical audits (6.3.3).
    store: ObjectStore | None = None

    @activity.defn(name="research_site_discover")
    async def discover(self, request: SiteReadRequest) -> SiteReadPlan:
        if self.fetcher is None:
            raise ApplicationError("this worker cannot fetch pages", type="capture_setup")
        try:
            ids = await sites.discover(
                self.maker, self.fetcher, request.org_id, request.site_read_id, self.store
            )
        except FetchUnavailableError as err:
            raise ApplicationError(err.detail or err.code, type=err.code) from None
        except ProblemError as problem:
            raise as_application_error(problem) from None
        return SiteReadPlan(capture_ids=ids)

    @activity.defn(name="research_site_finish")
    async def finish(self, request: SiteReadRequest) -> SiteReadReport:
        row = await sites.finish(self.maker, request.org_id, request.site_read_id)
        return SiteReadReport(site_read_id=row.id, status=row.status, reason=row.reason)

    @activity.defn(name="research_site_fail")
    async def fail(
        self, request: SiteReadRequest, reason: str, detail: str | None
    ) -> SiteReadReport:
        row = await sites.fail(self.maker, request.org_id, request.site_read_id, reason, detail)
        return SiteReadReport(site_read_id=row.id, status=row.status, reason=row.reason)


@dataclass
class BrandScanActivities:
    """Scans a finished read of the brand's own site for its profile (mos.research.brand_scan),
    then copies the pictures it found (mos.research.scan_pictures). Runs on the connectors
    pool, the only one with a page fetcher (style sheets, pictures); parses each page in a
    child process."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    fetcher: PageFetcher | None = None
    # Every found picture is scanned before it is kept; none (no scanner) keeps none.
    scanner: Scanner | None = None

    @activity.defn(name="research_brand_scan")
    async def run(self, request: BrandScanRequest) -> BrandScanReport:
        async with _heartbeats(activity.info().heartbeat_timeout):
            try:
                made = await brand_scans.scan(
                    self.maker, self.store, self.fetcher, request.org_id, request.site_read_id
                )
                # Our own copies of the pictures it found, for setup to show.
                if made is not None and made.status == "scanned" and self.fetcher is not None:
                    await scan_pictures.copy(
                        self.maker,
                        self.store,
                        self.fetcher,
                        request.org_id,
                        made.id,
                        scanner=self.scanner,
                    )
            except ProblemError as problem:
                raise as_application_error(problem) from None
        if made is None:
            return BrandScanReport(site_read_id=request.site_read_id)
        return BrandScanReport(
            site_read_id=request.site_read_id, scan_id=made.id, status=made.status
        )


@dataclass
class SiteAuditActivities:
    """Audits a site from a finished read of it (mos.website.audit). Reads the read's stored
    pages; parses each in a child process."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore

    @activity.defn(name="website_site_audit")
    async def run(self, request: SiteAuditRequest) -> SiteAuditReport:
        async with _heartbeats(activity.info().heartbeat_timeout):
            try:
                made = await site_audits.audit_read(
                    self.maker, self.store, request.org_id, request.site_read_id
                )
            except ProblemError as problem:
                raise as_application_error(problem) from None
        if made is None:
            return SiteAuditReport(site_read_id=request.site_read_id)
        return SiteAuditReport(
            site_read_id=request.site_read_id,
            audit_id=made.id,
            found=made.found,
            opened=made.opened,
            fixed=made.fixed,
        )


@dataclass
class DeletionActivities:
    """Reads organization deletions and purges due ones (mos.data_rights.deletion). The purge
    runs as its own database role; without one configured it refuses."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    purge_maker: async_sessionmaker[AsyncSession] | None
    events: Redis | None

    @activity.defn(name="org_deletion_check")
    async def check(self, org_id: UUID, deletion_id: UUID) -> OrgDeletionCheck:
        async with tenant_session(_system(org_id), self.maker) as session:
            row = await session.get(OrgDeletion, deletion_id)
            if row is None:
                raise as_application_error(not_found("deletion"))
            return OrgDeletionCheck(status=row.status, purge_after=row.purge_after)

    @activity.defn(name="org_deletion_purge")
    async def purge(self, request: OrgDeletionRequest) -> OrgDeletionReport:
        if self.purge_maker is None:
            raise ApplicationError("no purge database role is configured", type="purge_setup")
        async with _heartbeats(activity.info().heartbeat_timeout):
            try:
                done = await deletion.purge(
                    self.maker,
                    self.purge_maker,
                    self.store,
                    request.org_id,
                    request.deletion_id,
                    datetime.now(UTC),
                )
            except deletion.PurgeSetupError as err:
                # Retrying cannot fix grants; an operator must (the workflow fails loudly).
                raise ApplicationError(str(err), type="purge_setup", non_retryable=True) from None
        if done.status == "purged" and self.events is not None:
            # The organization's live event stream goes too.
            await self.events.delete(stream_key(request.org_id))
        return OrgDeletionReport(status=done.status, rows=done.rows, objects=done.objects)

    @activity.defn(name="audit_retention_expire")
    async def expire_retention(self) -> RetentionReport:
        """Removes what was kept of organizations purged more than ten years ago."""
        if self.purge_maker is None:
            raise ApplicationError("no purge database role is configured", type="purge_setup")
        async with _heartbeats(activity.info().heartbeat_timeout):
            expired = await deletion.expire_retention(self.purge_maker)
        return RetentionReport(
            organizations=[e.org_id for e in expired],
            audit_events=sum(e.audit_events for e in expired),
        )


@dataclass
class AuditActivities:
    """Checks every organization's audit hash chain (backlog 1.2.6), as the read-only
    ``mos_auditor`` role; without one configured it refuses."""

    auditor_maker: async_sessionmaker[AsyncSession] | None

    @activity.defn(name="audit_verify_chains")
    async def verify(self) -> AuditVerifyReport:
        if self.auditor_maker is None:
            raise ApplicationError("no auditor database role is configured", type="auditor_setup")
        async with (
            _heartbeats(activity.info().heartbeat_timeout),
            self.auditor_maker() as session,
            session.begin(),
        ):
            chains = await audit.verify_all(session)
        broken = [
            AuditChainBreak(
                org_id=c.org_id,
                first_broken_seq=c.report.first_broken_seq,
                events_checked=c.report.events_checked,
            )
            for c in chains
            if not c.report.ok
        ]
        for b in broken:
            # One error per organization, for alerting; nothing about the events themselves.
            logger.error(
                "audit chain broken",
                extra={"organization_id": str(b.org_id), "first_broken_seq": b.first_broken_seq},
            )
        return AuditVerifyReport(
            organizations=len(chains),
            events=sum(c.report.events_checked for c in chains),
            broken=broken,
        )


@asynccontextmanager
async def _heartbeats(limit: timedelta | None) -> AsyncIterator[None]:
    """Heartbeats while the body runs (model calls can take minutes), so a killed worker is
    noticed after ``limit`` rather than the activity's whole time limit."""

    async def beat(every: float) -> None:
        while True:
            activity.heartbeat()
            await asyncio.sleep(every)

    if limit is None:
        yield
        return
    task = asyncio.create_task(beat(limit.total_seconds() / 3))
    try:
        yield
    finally:
        task.cancel()


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _state(found: publishing.Attempt) -> PublicationState:
    return PublicationState(
        status=found.status,
        scheduled_at=found.scheduled_at,
        retry_after_seconds=found.retry_after_seconds,
        final=found.final,
    )


@dataclass
class PublishCheckActivities:
    """Where a publication stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="publish_check")
    async def check(self, org_id: UUID, publication_id: UUID) -> PublicationState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _state(await publishing.check(session, publication_id))


@dataclass
class PublishActivities:
    """One attempt to publish (connectors pool: it calls the platform through the connector
    worker step, with a single-use execution token)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    # Opens the account's sign-in for a platform reached with one (Meta, a pasted token).
    credentials: CredentialAccess | None = None

    @activity.defn(name="publish_attempt")
    async def attempt(self, org_id: UUID, publication_id: UUID) -> PublicationState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        # Two transactions: the attempt is committed as under way before the platform is
        # called, so a worker stopped mid-send never makes the retry post it again (t1-01).
        found = await publishing.attempt(
            self.maker,
            ctx,
            self.store,
            self.tokens,
            publication_id,
            self.limiter,
            credentials=self.credentials,
        )
        return _state(found)


def _reply_state(found: replies.ReplyAttempt) -> ReplyState:
    return ReplyState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class ReplyCheckActivities:
    """Where a reply stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="reply_check")
    async def check(self, org_id: UUID, reply_id: UUID) -> ReplyState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _reply_state(await replies.check(session, reply_id))


@dataclass
class ReplyActivities:
    """One attempt to send a reply (connectors pool, like publishing). A WhatsApp reply
    (a person's or the sales assistant's) first reads the number's new customer messages,
    so a STOP sent since the last sync stops it; the attempt then reads consent again."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    # Opens the account's sign-in to read its customers' messages first (platforms that
    # need one).
    credentials: CredentialAccess | None = None

    @activity.defn(name="reply_attempt")
    async def attempt(self, org_id: UUID, reply_id: UUID) -> ReplyState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            target = await replies.account_to_read(session, reply_id)
        if target is not None:
            await read_whatsapp_messages(
                self.maker,
                self.store,
                self.limiter,
                self.credentials,
                org_id,
                target,
                f"reply {reply_id}",
            )
        async with stepped_session(ctx, self.maker) as session:
            found = await replies.attempt(
                session, ctx, self.store, self.tokens, reply_id, self.limiter, steps=True
            )
        return _reply_state(found)


def _crm_sync_state(found: crm_syncs.Attempt) -> ReplyState:
    return ReplyState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class CrmSyncCheckActivities:
    """Where a CRM sync stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="crm_sync_check")
    async def check(self, org_id: UUID, sync_id: UUID) -> ReplyState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _crm_sync_state(await crm_syncs.check(session, sync_id))


@dataclass
class CrmSyncActivities:
    """One attempt to write a CRM sync (connectors pool, like replies)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="crm_sync_attempt")
    async def attempt(self, org_id: UUID, sync_id: UUID) -> ReplyState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            found = await crm_syncs.attempt(
                session, ctx, self.store, self.tokens, sync_id, self.limiter
            )
        return _crm_sync_state(found)


def _review_reply_state(found: review_replies.Attempt) -> ReplyState:
    return ReplyState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class ReviewReplyCheckActivities:
    """Where a review reply stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="review_reply_check")
    async def check(self, org_id: UUID, reply_id: UUID) -> ReplyState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _review_reply_state(await review_replies.check(session, reply_id))


@dataclass
class ReviewReplyActivities:
    """One attempt to send a reply to a review (connectors pool, like comment replies)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="review_reply_attempt")
    async def attempt(self, org_id: UUID, reply_id: UUID) -> ReplyState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with stepped_session(ctx, self.maker) as session:
            found = await review_replies.attempt(
                session, ctx, self.store, self.tokens, reply_id, self.limiter, steps=True
            )
        return _review_reply_state(found)


def _listing_update_state(found: listing_updates.Attempt) -> ReplyState:
    return ReplyState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class ListingUpdateCheckActivities:
    """Where a change to the business listing stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="listing_update_check")
    async def check(self, org_id: UUID, update_id: UUID) -> ReplyState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _listing_update_state(await listing_updates.check(session, update_id))


@dataclass
class ListingUpdateActivities:
    """One attempt to send a change to the business listing (connectors pool)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="listing_update_attempt")
    async def attempt(self, org_id: UUID, update_id: UUID) -> ReplyState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with stepped_session(ctx, self.maker) as session:
            found = await listing_updates.attempt(
                session, ctx, self.store, self.tokens, update_id, self.limiter, steps=True
            )
        return _listing_update_state(found)


def _change_state(found: post_changes.ChangeAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class ChangeCheckActivities:
    """Where a change to a published post stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="publication_change_check")
    async def check(self, org_id: UUID, change_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _change_state(await post_changes.check(session, change_id))


@dataclass
class ChangeActivities:
    """One attempt to edit or delete a published post (connectors pool, like publishing)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    credentials: CredentialAccess | None = None

    @activity.defn(name="publication_change_attempt")
    async def attempt(self, org_id: UUID, change_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with stepped_session(ctx, self.maker) as session:
            found = await post_changes.attempt(
                session,
                ctx,
                self.store,
                self.tokens,
                change_id,
                self.limiter,
                self.credentials,
                steps=True,
            )
        return _change_state(found)


def _site_state(found: site_publishing.SiteAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class SiteChangeCheckActivities:
    """Where a site change on its way to the site stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="site_change_check")
    async def check(self, org_id: UUID, change_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _site_state(await site_publishing.check(session, change_id))


@dataclass
class SiteChangeActivities:
    """One attempt to publish a site change or its rollback (connectors pool, like
    publishing): checks, the gateway request, the CMS write and its verification."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    credentials: CredentialAccess | None = None

    @activity.defn(name="site_change_attempt")
    async def attempt(self, org_id: UUID, change_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            found = await site_publishing.attempt(
                session,
                ctx,
                self.store,
                self.tokens,
                change_id,
                self.limiter,
                self.credentials,
            )
        return _site_state(found)


def _campaign_state(found: email_sending.CampaignAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class EmailCampaignCheckActivities:
    """Where an email campaign on its way stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="email_campaign_check")
    async def check(self, org_id: UUID, campaign_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _campaign_state(await email_sending.check(session, campaign_id))


@dataclass
class EmailCampaignActivities:
    """One batch of an email campaign (connectors pool, like publishing): the batch is
    claimed and committed, then sent through the connector worker."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    mail: MailConfig | None
    credentials: CredentialAccess | None = None

    @activity.defn(name="email_campaign_batch")
    async def batch(self, org_id: UUID, campaign_id: UUID) -> ChangeState:
        if self.tokens is None or self.mail is None:
            raise ApplicationError(
                "execution tokens or unsubscribe links are not configured", type="publish_setup"
            )
        found = await email_sending.attempt(
            self.maker,
            _system(org_id),
            self.store,
            self.tokens,
            self.mail,
            campaign_id,
            self.limiter,
            self.credentials,
        )
        return _campaign_state(found)


@dataclass
class EmailTestSendCheckActivities:
    """Where a test send stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="email_test_check")
    async def check(self, org_id: UUID, test_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _campaign_state(await email_proofs.check(session, test_id))


@dataclass
class EmailTestSendActivities:
    """One test send (connectors pool): claimed and committed, then sent through the
    connector worker."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    mail: MailConfig | None

    @activity.defn(name="email_test_send")
    async def send(self, org_id: UUID, test_id: UUID) -> ChangeState:
        if self.tokens is None or self.mail is None:
            raise ApplicationError(
                "execution tokens or unsubscribe links are not configured", type="publish_setup"
            )
        found = await email_proofs.attempt(
            self.maker, _system(org_id), self.store, self.tokens, self.mail, test_id, self.limiter
        )
        return _campaign_state(found)


def _template_state(found: whatsapp_templates.TemplateAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class WhatsAppTemplateCheckActivities:
    """Where a WhatsApp template on its way to Meta stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="whatsapp_template_check")
    async def check(self, org_id: UUID, template_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _template_state(await whatsapp_templates.check(session, template_id))


@dataclass
class WhatsAppTemplateActivities:
    """One attempt to submit a WhatsApp template (connectors pool, like publishing)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="whatsapp_template_attempt")
    async def attempt(self, org_id: UUID, template_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with stepped_session(ctx, self.maker) as session:
            found = await whatsapp_templates.attempt(
                session, ctx, self.store, self.tokens, template_id, self.limiter, steps=True
            )
        return _template_state(found)


def _broadcast_state(found: whatsapp_broadcasting.BroadcastAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class WhatsAppBroadcastCheckActivities:
    """Where a WhatsApp broadcast on its way stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="whatsapp_broadcast_check")
    async def check(self, org_id: UUID, broadcast_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _broadcast_state(await whatsapp_broadcasting.check(session, broadcast_id))


@dataclass
class WhatsAppBroadcastActivities:
    """One batch of a WhatsApp broadcast (connectors pool, like publishing): the batch is
    claimed and committed, then sent through the connector worker."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    # Opens the account's sign-in to read its customers' messages first (platforms that
    # need one).
    credentials: CredentialAccess | None = None

    async def _read_messages(self, org_id: UUID, broadcast_id: UUID) -> None:
        """Customers' messages up to now, so a STOP sent since the last sync opts its sender
        out before the batch is claimed (consent is read again at claim and at send)."""
        async with tenant_session(_system(org_id), self.maker) as session:
            target = await whatsapp_broadcasting.account_to_read(session, broadcast_id)
        if target is None:
            return
        await read_whatsapp_messages(
            self.maker,
            self.store,
            self.limiter,
            self.credentials,
            org_id,
            target,
            f"broadcast {broadcast_id}",
        )

    @activity.defn(name="whatsapp_broadcast_batch")
    async def batch(self, org_id: UUID, broadcast_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        await self._read_messages(org_id, broadcast_id)
        found = await whatsapp_broadcasting.attempt(
            self.maker,
            _system(org_id),
            self.store,
            self.tokens,
            broadcast_id,
            self.limiter,
            held=community_whatsapp.waiting_stops,
        )
        return _broadcast_state(found)


def _launch_state(found: ad_launch.LaunchAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class AdCampaignCheckActivities:
    """Where a paid campaign's launch stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="ad_campaign_check")
    async def check(self, org_id: UUID, campaign_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _launch_state(await ad_launch.check(session, campaign_id))


@dataclass
class AdCampaignActivities:
    """One attempt to launch a paid campaign (connectors pool, like publishing)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    credentials: CredentialAccess | None = None

    @activity.defn(name="ad_campaign_attempt")
    async def attempt(self, org_id: UUID, campaign_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with stepped_session(ctx, self.maker) as session:
            found = await ad_launch.attempt(
                session,
                ctx,
                self.store,
                self.tokens,
                campaign_id,
                self.limiter,
                self.credentials,
                steps=True,
            )
        return _launch_state(found)


def _decision_state(found: ad_decisions.DecisionAttempt) -> ChangeState:
    return ChangeState(
        status=found.status, retry_after_seconds=found.retry_after_seconds, final=found.final
    )


@dataclass
class AdDecisionCheckActivities:
    """Where a decision about a running paid campaign stands (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="ad_decision_check")
    async def check(self, org_id: UUID, decision_id: UUID) -> ChangeState:
        async with tenant_session(_system(org_id), self.maker) as session:
            return _decision_state(await ad_decisions.check(session, decision_id))


@dataclass
class AdDecisionActivities:
    """One attempt to run a decision about a paid campaign (connectors pool)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None
    credentials: CredentialAccess | None = None

    @activity.defn(name="ad_decision_attempt")
    async def attempt(self, org_id: UUID, decision_id: UUID) -> ChangeState:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            found = await ad_decisions.attempt(
                session, ctx, self.store, self.tokens, decision_id, self.limiter, self.credentials
            )
        return _decision_state(found)


@dataclass
class AdOutcomesActivities:
    """Observed outcomes of paid campaign decisions on one ad account (orchestration pool:
    it reads stored numbers only)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="ad_outcomes_evaluate")
    async def evaluate(self, org_id: UUID, integration_account_id: UUID) -> AdOutcomesReport:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await ad_outcomes.evaluate_due(session, ctx, integration_account_id)
            # In the same transaction: an optimization decision is evaluated exactly when
            # the ad decision that carried it out is (8.2.3).
            followed = await optimization_outcomes.follow(session, ctx)
        return AdOutcomesReport(
            evaluated=done.evaluated, waiting=done.waiting, optimization_evaluated=followed
        )


@dataclass
class SpendCheckActivities:
    """Daily spend checks of one ad account (orchestration pool: it reads stored spend and
    reservations only)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="spend_check_run")
    async def run(
        self, org_id: UUID, integration_account_id: UUID, sync_run_id: UUID
    ) -> SpendCheckReport:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await spend_checks.check(
                session, ctx, integration_account_id, sync_run_id=sync_run_id
            )
            # After each read of the account: its campaigns past their last day end.
            await ad_launch.end_past(session, ctx, integration_account_id)
        return SpendCheckReport(days=done.days, alerted=done.alerted)

    @activity.defn(name="budget_stop_check")
    async def budgets(self, org_id: UUID, integration_account_id: UUID, sync_run_id: UUID) -> int:
        """The hard budgets this read's spend reached (new ones)."""
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            reached = await budget_stops.check(
                session, ctx, integration_account_id, sync_run_id=sync_run_id
            )
        return len(reached)


@dataclass
class BudgetStopActivities:
    """One round of pausing the campaigns under a reached hard budget (connectors pool)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="budget_stop_round")
    async def round(self, org_id: UUID, stop_id: UUID) -> CampaignPauseRound:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await budget_stops.run(
                session, ctx, self.store, self.tokens, stop_id, self.limiter
            )
        return CampaignPauseRound(
            paused=done.paused,
            failed=done.failed,
            pending=done.pending,
            retry_after_seconds=done.retry_after_seconds,
        )


@dataclass
class CampaignPauseActivities:
    """One round of pausing the platform's campaigns under a pause (connectors pool)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    tokens: TokenConfig | None

    @activity.defn(name="campaign_pause_round")
    async def round(self, org_id: UUID, pause_id: UUID) -> CampaignPauseRound:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await ad_pausing.run(
                session, ctx, self.store, self.tokens, pause_id, self.limiter
            )
        return CampaignPauseRound(
            paused=done.paused,
            failed=done.failed,
            pending=done.pending,
            retry_after_seconds=done.retry_after_seconds,
        )


@dataclass
class ScheduledTaskActivities:
    """The scheduled task runner's steps (orchestration pool: database work only; no kind
    has an external side effect). Each run commits what it made with its finished row, so
    running it again finds it finished."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="scheduled_tasks_due")
    async def due(self) -> DueOrganizations:
        async with self.maker() as session, session.begin():
            return DueOrganizations(org_ids=await scheduled_tasks.due_orgs(session))

    @activity.defn(name="scheduled_tasks_claim")
    async def claim(self, org_id: UUID) -> ClaimedRuns:
        async with tenant_session(_system(org_id), self.maker) as session:
            return ClaimedRuns(run_ids=await scheduled_tasks.claim(session))

    @activity.defn(name="scheduled_task_run")
    async def run(self, org_id: UUID, run_id: UUID) -> ScheduledRunReport:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await scheduled_tasks.execute(session, ctx, run_id)
            return ScheduledRunReport(
                run_id=done.id, status=done.status, reason_code=done.reason_code
            )

    @activity.defn(name="scheduled_task_run_fail")
    async def fail(self, org_id: UUID, run_id: UUID) -> ScheduledRunReport:
        async with tenant_session(_system(org_id), self.maker) as session:
            done = await scheduled_tasks.fail(session, run_id)
            if done is None:
                return ScheduledRunReport(run_id=run_id, status="missing")
            return ScheduledRunReport(
                run_id=done.id, status=done.status, reason_code=done.reason_code
            )


@dataclass
class RadarReadActivities:
    """One live Spark Radar read (connectors pool): Business Discovery with the brand's own
    Instagram token, which only this worker can get. A rate limit or an unreachable platform
    is retried; any other refusal is kept on the account in words."""

    maker: async_sessionmaker[AsyncSession]
    limiter: RateLimiter | None = None
    credentials: CredentialAccess | None = None

    @activity.defn(name="radar_read")
    async def read(self, request: RadarReadRequest) -> RadarReadReport:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                row = await radar.read_live(
                    session, ctx, request.account_id, self.credentials, limiter=self.limiter
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None
        if row is None:
            return RadarReadReport(read=False)
        return RadarReadReport(read=row.read_problem is None, problem=row.read_problem)


@dataclass
class RecoveryActivities:
    """The customer follow-ups sender's steps: booking follow-ups (``mos.recovery``) and
    review asks (``mos.review_asks``). ``due`` is database work only (orchestration pool);
    ``round`` runs in the connectors pool, because asking to send a WhatsApp broadcast
    reads the number's limits and rates from the platform, which needs the credentials
    only that worker holds. A round commits what it asked with the follow-ups and asks it
    marked, so running it again finds them sending."""

    maker: async_sessionmaker[AsyncSession]
    credentials: CredentialAccess | None = None

    @activity.defn(name="recovery_due")
    async def due(self) -> DueOrganizations:
        async with self.maker() as session, session.begin():
            either = await recovery_sending.due_orgs(session)
            for org_id in await review_ask_sending.due_orgs(session):
                if org_id not in either:
                    either.append(org_id)
            return DueOrganizations(org_ids=either)

    @activity.defn(name="recovery_round")
    async def round(self, org_id: UUID) -> RecoveryRound:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            done = await recovery_sending.run(session, ctx, credentials=self.credentials)
        # Its own transaction, committed after the booking round: a retry runs both again,
        # and each finds what it already asked sending.
        async with tenant_session(ctx, self.maker) as session:
            asks = await review_ask_sending.run(session, ctx, credentials=self.credentials)
        return RecoveryRound(
            rules=done.rules,
            planned=done.planned,
            requested=done.requested,
            skipped=done.skipped,
            failed=done.failed,
            sent=done.sent,
            paused=len(done.paused),
            ask_rules=asks.rules,
            asks_requested=asks.requested,
            asks_sent=asks.sent,
            asks_paused=len(asks.paused),
        )


# What each workflow kind records on its item when it stops trying after a long outage.
_GAVE_UP: dict[str, Callable[[AsyncSession, OrgContext, UUID], Awaitable[object]]] = {
    "reply": replies.gave_up,
    "review_reply": review_replies.gave_up,
    "listing_update": listing_updates.gave_up,
    "publication_change": post_changes.gave_up,
    "whatsapp_template": whatsapp_templates.gave_up,
    "ad_campaign": ad_launch.gave_up,
    "email_campaign": email_sending.gave_up,
    "whatsapp_broadcast": whatsapp_broadcasting.gave_up,
}


@dataclass
class GaveUpActivities:
    """A workflow with an outside action that stopped trying after a long outage records
    that on its item (t5-01), with a plain reason, so nothing is left "in progress" for
    good: what may have gone is held as unknown, the rest failed (orchestration pool)."""

    maker: async_sessionmaker[AsyncSession]

    @activity.defn(name="gave_up")
    async def record(self, kind: str, org_id: UUID, item_id: UUID) -> None:
        mark = _GAVE_UP.get(kind)
        if mark is None:
            raise ApplicationError(
                f"no item kind {kind!r}", type="gave_up_kind", non_retryable=True
            )
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            await mark(session, ctx, item_id)


# The days each round's funnel readings bring up to date, as for orders.
LEAD_READING_DAYS: Final = 90


@dataclass
class LeadHuntActivities:
    """Lead Hunter's scheduled pass (``mos.leads.hunter``): database work only,
    orchestration pool. ``due`` lists the organizations with something new or a follow-up
    due; ``round`` hunts each of their brands, sends the follow-up alerts that are due and
    brings each brand's funnel readings on Results up to date (``mos.leads.funnel`` counts,
    ``mos.measurement.lead_readings`` records the last ``LEAD_READING_DAYS`` and today).
    Running it again finds nothing new, alerts nobody twice and writes no reading."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore

    @activity.defn(name="lead_hunts_due")
    async def due(self) -> DueOrganizations:
        async with self.maker() as session, session.begin():
            return DueOrganizations(org_ids=await lead_hunter.due_orgs(session))

    @activity.defn(name="lead_hunts_round")
    async def round(self, org_id: UUID) -> LeadHuntsRound:
        ctx = _system(org_id)
        async with tenant_session(ctx, self.maker) as session:
            now = datetime.now(UTC)
            done = await lead_hunter.round_(session, ctx, now)
            readings = 0
            for brand_id, realm in await lead_funnel.funnel_brands(session):
                if realm not in ("live", "demo"):
                    continue
                kind: Literal["live", "demo"] = "demo" if realm == "demo" else "live"
                zone_name = await session.scalar(select(Brand.timezone).where(Brand.id == brand_id))
                zone = known_zone(zone_name or "UTC")
                last = now.astimezone(zone).date()
                first = last - timedelta(days=LEAD_READING_DAYS)
                days = await lead_funnel.funnel_days(session, brand_id, first, last, zone.key, kind)
                ready = await lead_funnel.ready_now(session, brand_id, kind)
                recorded = await lead_readings.record(
                    session, ctx, self.store, brand_id, kind, first, last, days, ready
                )
                readings += recorded.written
        return LeadHuntsRound(
            brands=done.brands, found=done.found, alerted=done.alerted, readings=readings
        )


# The days each round brings up to date: the Money page's longest window and today.
ORDER_READING_DAYS: Final = 90
MAX_ORDER_READING_ORGS: Final = 5000


@dataclass
class OrderReadingActivities:
    """Brings Results' daily readings of each brand's orders up to date
    (``mos.measurement.orders``): database work and the raw file, orchestration pool.
    ``due`` lists the organizations with orders in the last 91 days (migration 0425);
    ``round`` reads each of their brands' last 90 days and today, per realm, and records
    what changed. Running it again with no new order writes nothing."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore

    @activity.defn(name="order_readings_due")
    async def due(self) -> DueOrganizations:
        async with self.maker() as session, session.begin():
            found = await session.scalars(
                text("SELECT mos_order_reading_orgs(:limit)"), {"limit": MAX_ORDER_READING_ORGS}
            )
            return DueOrganizations(org_ids=list(found))

    @activity.defn(name="order_readings_round")
    async def round(self, org_id: UUID) -> OrderReadingsRound:
        ctx = _system(org_id)
        now = datetime.now(UTC)
        report = OrderReadingsRound()
        async with tenant_session(ctx, self.maker) as session:
            since = now - timedelta(days=ORDER_READING_DAYS + 1)
            pairs = (
                await session.execute(
                    select(CustomerOrder.brand_id, CustomerOrder.data_realm, Brand.timezone)
                    .join(Brand, Brand.id == CustomerOrder.brand_id)
                    .where(
                        CustomerOrder.ordered_at >= since,
                        CustomerOrder.data_realm.in_(("live", "demo")),
                    )
                    .distinct()
                )
            ).all()
            for brand_id, realm, zone_name in sorted(pairs, key=lambda p: (str(p[0]), p[1])):
                zone = known_zone(zone_name or "UTC")
                last = now.astimezone(zone).date()
                first = last - timedelta(days=ORDER_READING_DAYS)
                kind: Literal["live", "demo"] = "demo" if realm == "demo" else "live"
                # Refunds made before today count, as on Money (today's are not in yet).
                days = await commerce.order_days(
                    session,
                    brand_id,
                    first,
                    last,
                    zone.key,
                    realm=kind,
                    refunds_before=datetime.combine(last, time(), zone),
                )
                done = await order_readings.record(
                    session, ctx, self.store, brand_id, kind, first, last, days
                )
                report.brands += 1
                report.written += done.written
        return report
