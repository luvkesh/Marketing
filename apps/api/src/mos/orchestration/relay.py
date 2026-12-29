"""The outbox relay process (``python -m mos.cli outbox-relay``; ORCHESTRATION_DESIGN.md §2).

Each pending event is appended to its organization's Redis stream (``mos:events:<org id>``,
trimmed to about ``outbox_stream_maxlen`` entries), and events that workflows act on are
turned into Temporal calls:

- ``governance.approval.requested`` starts ``ApprovalWait`` for the approval (an existing
  run under the same id is joined, a finished one is left alone), so every approval expires
  at its deadline;
- ``governance.approval.decided`` signals that run to read the decision now, and the
  ``Publish`` run of a publication, or the paid campaign launch or decision, waiting on it.
  A run that is not there is fine: the decision is in Postgres, which is what the workflow reads;
- ``integration.connected`` starts the account's scheduled syncs (``AccountSync``), or tells
  the running one to plan again; ``integration.revoked`` and ``integration.expired`` tell
  it to plan again, so it stops or pauses syncing at once; ``integration.meta_notice``
  (Meta's webhook) starts a read at once of what changed (``IntegrationSync``);
- ``data_export.requested`` starts ``DataExport`` for the export (once per export);
- ``integration.sign_in_released`` starts ``SignInRelease``, which revokes the grant at the
  provider (unless another sign-in of the same person uses it) and deletes the sign-in.
- ``research.capture_requested`` starts ``WebCapture``, which reads the requested web page
  into research once (or records why it could not);
- ``research.business_draft_requested`` starts ``BusinessDraft``, which has the business
  profiler write a new business's setup answers from its site.
- ``creative.prompt_refinement_requested`` starts ``PromptRefinement``, which has the prompt
  writer rewrite a person's words as an instruction for the AI;
- ``research.trend_scout_requested`` starts ``TrendScout``, which has the trend scout name the
  big events and viral trends ahead, with no source read.
- ``creative.video_plan_requested`` starts ``VideoDirector``, which has the AI director plan
  a video's hook, scenes and ending from a person's idea.
- ``radar.read_requested`` starts ``RadarRead``, which reads one live Spark Radar account in
  the connector worker with the brand's own Instagram account (a running read is joined);
- ``research.profile_draft_requested`` starts ``ProfileDraft``, which has the brand profiler
  propose guideline sections from a site read once (they then wait for people);
- ``research.site_read_requested`` starts ``SiteRead``, which reads the brand's own website
  (robots.txt, the sitemaps, then at most 50 pages one at a time) into research once;
- ``research.site_read_finished`` starts ``SiteAudit``, which audits the brand's site at
  that domain from what the read stored (backlog 6.3.3) once, and ``BrandScan``, which
  reads the brand's name, colours, fonts, logos, images and products from it (1.4.7) once;
- ``ai_search.check_requested`` starts ``AiSearchCheck``, which asks the live assistants of
  an AI search visibility check;
- ``map_grid.check_requested`` starts ``MapGridCheck``, which ranks the points of a live Map
  Grid check with Google's Places API;
- ``research.brand_scan_media_requested`` starts ``BrandScanMedia``, which copies the photos
  and logos a person kept from a website scan into the media library once per request;
- ``planning.monthly_plan_requested`` starts ``MonthlyPlan``, which has the CMO monthly
  planner draft the plan once (it ends proposed, applied, escalated, refused or failed);
- ``planning.month_kit_requested`` starts ``MonthKit``, which plans a month in one go once:
  the kit's ideas, a strategy draft and its monthly plan (it ends ready or failed);
- ``creative.production_requested`` starts ``ContentProduction``, which has the copywriter
  write and the Brand Guardian review master content for a brief once (it ends ready or
  escalated for people, or failed);
- ``creative.adaptation_production_requested`` starts ``AdaptationProduction``, which has the
  social writer adapt master content to the formats asked for and the Brand Guardian review
  each adaptation once (it ends ready or escalated for people, or failed);
- ``creative.video_requested`` starts ``VideoGeneration``, which has the media provider
  make the requested video and keeps it as an asset version once (or records why not);
- ``creative.video_project_make_requested`` starts ``VideoMaker`` once per run of a planned
  video, which makes its clips and cuts it to every size;
- ``creative.clip_source_uploaded`` starts ``ClipMine`` once per run of a long video, which
  checks it, hears its words, picks its moments and cuts each into a short vertical clip;
- ``research.question_asked`` starts ``ResearchQuestion``, which has the research agent
  answer the question once (its findings then wait for people, or the question fails);
- ``assistant.turn_requested`` starts ``AssistantTurn``, which has the assistant answer one
  person's message once (answered, held or failed, for that person to read);
- ``opportunities.suggestions_requested`` starts ``OpportunitySuggestion``, which has the
  opportunity analyst answer once (its candidates then wait for people, or the request
  fails);
- ``languages.translation_run_requested`` starts ``TranslationDraft``, which has the
  translator draft one language version (backlog L.4).
- ``creative.note_run_requested`` starts ``DraftNotes``, which has the note editor handle a
  draft's open notes once (a new version sent for checks, replies, or the ask fails);
- ``creative.qa_team_requested`` starts ``QaTeam``, which has the QA team (Brand Guardian,
  content critic) review one draft version;
- ``publishing.publication.scheduled`` (by API) starts ``Publish``, which publishes it at its
  time, and ``publishing.publication.rescheduled`` / ``cancelled`` signal it to read the
  publication again (signal-with-start, so a rescheduled hold starts a new run);
- ``community.reply.requested`` starts ``Reply``, which sends a person's reply to a comment
  through the gateway and the connector worker (once, verified);
- ``leads.crm_sync.requested`` starts ``CrmSync``, which writes a person's sync of scored
  leads to the brand's CRM through the gateway and the connector worker;
- ``reviews.reply.requested`` starts ``ReviewReply``, the same for a reply to a review;
- ``listing.update.requested`` starts ``ListingUpdate``, the same for a change to the brand's
  business listing (an offer or an update post, opening hours, a photo);
- ``publishing.change.requested`` starts ``PublicationChange``, which edits or deletes a
  published post through the gateway and the connector worker (once, verified);
- ``website.change.queued`` starts ``SiteChange``, which publishes an approved site change
  or a rollback through the gateway and the CMS connector (once, verified);
- ``email.campaign.queued`` starts ``EmailCampaign``, which sends a campaign in batches
  through the gateway and the email connector (one message per contact), and
  ``email.campaign.cancelled`` signals it to read the campaign again;
- ``email.test.queued`` starts ``EmailTestSend``, which sends one test of a campaign's
  email to the person who asked, through the gateway and the email connector;
- ``notices.digest.queued`` starts ``ApprovalDigest``, which sends one person's daily
  approval digest through the gateway and the platform's notice sender (once);
- ``notices.daily_grow.queued`` starts ``DailyGrowNotice``, which sends one person's morning
  email of The Daily Grow the same way (once);
- ``whatsapp.template.queued`` starts ``WhatsAppTemplate``, which submits a message template
  for Meta's review through the gateway and the WhatsApp connector (once, found before any
  resend);
- ``whatsapp.broadcast.queued`` starts ``WhatsAppBroadcast``, which sends a broadcast in
  batches paced by the messaging limit through the gateway and the WhatsApp connector (one
  message per contact), and ``whatsapp.broadcast.cancelled`` signals it to read it again;
- ``governance.pause.activated`` and ``governance.pause.platform_requested`` start
  ``CampaignPause`` for a pause that also pauses the platform's campaigns, which asks for an
  ``ads.pause`` per active paid campaign under it (once per pause and campaign, verified);
- ``ads.campaign.launch_requested`` starts ``AdCampaign``, which launches a paid campaign
  through the gateway and the ad platform's connector (made paused, read back, turned on,
  verified; a lost answer found in the ad account before any retry);
- ``ads.decision.requested`` starts ``AdDecision``, which pauses or resumes a running paid
  campaign through the gateway and the connector (read back; a lost answer asked again);
- ``budget.spend_read`` starts ``AdOutcomes`` for the synced ad account, which fills in
  the observed outcome of each decision whose days are over and settled, and
  ``SpendCheck``, which checks each day the read recorded against what the product's
  reservations allowed and alerts once per day past the organization's threshold, then
  records the hard budgets the read's spend reached;
- ``ads.budget_reached`` starts ``BudgetStop``, which asks for an ``ads.pause`` per active
  paid campaign under the reached budget, as the budget itself (once per stop and
  campaign, verified);
- ``community.triage_requested`` starts ``CommunityTriage``, which has the community manager
  sort the new comments and suggest replies once (people then send them, or it fails);
- ``whatsapp.assistant_requested`` starts ``SalesAssistant``, which has the sales assistant
  answer one customer message from the catalog; code then hands it to a person, keeps the
  answer as a draft, or asks the gateway for the reply (which ``Reply`` sends);
- ``website.seo_suggestions_requested`` starts ``SeoSuggestion``, which has the SEO
  strategist propose titles and descriptions once (people accept them as site change drafts);
- ``ads.review_requested`` starts ``AdReview``, which has the paid media agent propose
  decisions about the brand's running campaigns once (people approve or reject them);
- ``org.deletion_scheduled`` starts ``OrgDeletion``, which purges the organization when the
  deletion is due, and ``org.deletion_cancelled`` signals it to read the deletion again;
- events about a workflow run that a ``TaskGraph`` drives (the event names it as the run's
  ``driver``) wake that graph when more may run: a task approved or moved on, a task that
  ended badly, a new task, the run resumed from a hold. A running graph reads its graph
  again; an ended one starts again under the same id, with the default limits.

Delivery is at least once (``mos.outbox.relay``): stream readers deduplicate on ``id``, and
the Temporal calls are idempotent.
"""

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import date, timedelta
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from mos.core.config import Settings
from mos.core.observability import configure_logging
from mos.orchestration import client as temporal
from mos.orchestration import task_graph
from mos.orchestration.ai_search import AiSearchCheckRequest, AiSearchCheckWorkflow
from mos.orchestration.approval_digest import (
    ApprovalDigestRequest,
    ApprovalDigestWorkflow,
    DailyGrowNoticeRequest,
    DailyGrowNoticeWorkflow,
)
from mos.orchestration.clip_mine import ClipMineRequest, ClipMineWorkflow
from mos.orchestration.map_grid import MapGridCheckRequest, MapGridCheckWorkflow
from mos.orchestration.queues import task_queue
from mos.orchestration.site_media import BrandScanMediaRequest, BrandScanMediaWorkflow
from mos.orchestration.types import (
    ACCOUNT_CHANGED,
    AD_CAMPAIGN_CHANGED,
    AD_DECISION_CHANGED,
    APPROVAL_DECIDED,
    DELETION_CHANGED,
    EMAIL_CAMPAIGN_CHANGED,
    GRAPH_CHANGED,
    PUBLICATION_CHANGED,
    REPLY_CHANGED,
    REVIEW_REPLY_CHANGED,
    WHATSAPP_BROADCAST_CHANGED,
    AccountSyncRequest,
    AdaptationProductionRunRequest,
    AdCampaignRequest,
    AdDecisionRequest,
    AdOutcomesRequest,
    AdReviewRequest,
    ApprovalWaitRequest,
    AssistantTurnRunRequest,
    BrandScanRequest,
    BudgetStopRequest,
    BusinessDraftRunRequest,
    CampaignPauseRequest,
    CommunityTriageRequest,
    ContentProductionRunRequest,
    CrmSyncRequest,
    DataExportRequest,
    DraftNotesRunRequest,
    EmailCampaignRequest,
    EmailTestSendRequest,
    GraphRequest,
    ListingUpdateRequest,
    MonthKitRunRequest,
    MonthlyPlanRunRequest,
    OpportunitySuggestionRunRequest,
    OrgDeletionRequest,
    ProfileDraftRunRequest,
    PromptRefinementRunRequest,
    PublicationChangeRequest,
    PublishRequest,
    QaTeamRunRequest,
    RadarReadRequest,
    ReplyRequest,
    ResearchQuestionRunRequest,
    ReviewReplyRequest,
    SalesAssistantRequest,
    SeoSuggestionRequest,
    SignInReleaseRequest,
    SiteAuditRequest,
    SiteChangeRequest,
    SiteReadRequest,
    SpendCheckRequest,
    SyncRequest,
    TranslationDraftRequest,
    TrendScoutRunRequest,
    VideoDirectorRunRequest,
    WebCaptureRequest,
    WhatsAppBroadcastRequest,
    WhatsAppTemplateRequest,
)
from mos.orchestration.video import VideoGenerationWorkflow, VideoRunRequest
from mos.orchestration.video_maker import VideoMakerRequest, VideoMakerWorkflow
from mos.orchestration.workflows import (
    AccountSyncWorkflow,
    AdaptationProductionWorkflow,
    AdCampaignWorkflow,
    AdDecisionWorkflow,
    AdOutcomesWorkflow,
    AdReviewWorkflow,
    ApprovalWaitWorkflow,
    AssistantTurnWorkflow,
    BrandScanWorkflow,
    BudgetStopWorkflow,
    BusinessDraftWorkflow,
    CampaignPauseWorkflow,
    CommunityTriageWorkflow,
    ContentProductionWorkflow,
    CrmSyncWorkflow,
    DataExportWorkflow,
    DraftNotesWorkflow,
    EmailCampaignWorkflow,
    EmailTestSendWorkflow,
    IntegrationSyncWorkflow,
    ListingUpdateWorkflow,
    MonthKitWorkflow,
    MonthlyPlanWorkflow,
    OpportunitySuggestionWorkflow,
    OrgDeletionWorkflow,
    ProfileDraftWorkflow,
    PromptRefinementWorkflow,
    PublicationChangeWorkflow,
    PublishWorkflow,
    QaTeamWorkflow,
    RadarReadWorkflow,
    ReplyWorkflow,
    ResearchQuestionWorkflow,
    ReviewReplyWorkflow,
    SalesAssistantWorkflow,
    SeoSuggestionWorkflow,
    SignInReleaseWorkflow,
    SiteAuditWorkflow,
    SiteChangeWorkflow,
    SiteReadWorkflow,
    SpendCheckWorkflow,
    TaskGraphWorkflow,
    TranslationDraftWorkflow,
    TrendScoutWorkflow,
    VideoDirectorWorkflow,
    WebCaptureWorkflow,
    WhatsAppBroadcastWorkflow,
    WhatsAppTemplateWorkflow,
)
from mos.outbox import stream
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import UndeliverableError, relay_batch
from mos.workflow import state_machine as sm

logger = logging.getLogger("mos.orchestration.relay")

# The reply actions a decided request wakes the reply workflow for (mos.community.replies).
REPLY_ACTIONS = ("community.reply", "whatsapp.reply", "community.message_reply")
# Longest pause between attempts while the database, Redis or Temporal is failing.
MAX_BACKOFF_SECONDS = 60.0

# Workflows that do one item's outside action read all their state from Postgres, so a
# second delivery of their event (the operator's redeliver, t5-01) starts a new run when the
# earlier one ended failed, cancelled, terminated or timed out; one that completed is left
# alone, as before.
RESTART_FAILED = WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY


class Relay:
    """Delivers one event: the stream first, then the workflow call it stands for."""

    def __init__(self, redis: Redis, client: Client, queue: str, maxlen: int) -> None:
        self._redis = redis
        self._client = client
        self._queue = queue
        self._maxlen = maxlen
        self._handlers: dict[str, Callable[[OutboxEvent], Awaitable[None]]] = {
            "governance.approval.requested": self._start_approval_wait,
            "governance.approval.decided": self._signal_approval_wait,
            "integration.connected": self._start_account_sync,
            "integration.revoked": self._signal_account_sync,
            "integration.expired": self._signal_account_sync,
            "integration.backfill_requested": self._start_backfill,
            "integration.meta_notice": self._start_notice_read,
            "workflow.state_changed": self._wake_graph,
            "task.state_changed": self._wake_graph,
            "task.created": self._wake_graph,
            "data_export.requested": self._start_data_export,
            "org.deletion_scheduled": self._start_org_deletion,
            "org.deletion_cancelled": self._signal_org_deletion,
            "integration.sign_in_released": self._start_sign_in_release,
            "research.capture_requested": self._start_web_capture,
            "research.site_read_requested": self._start_site_read,
            "research.site_read_finished": self._start_site_audit,
            "research.profile_draft_requested": self._start_profile_draft,
            "research.business_draft_requested": self._start_business_draft,
            "research.trend_scout_requested": self._start_trend_scout,
            "creative.video_plan_requested": self._start_video_director,
            "radar.read_requested": self._start_radar_read,
            "creative.prompt_refinement_requested": self._start_prompt_refinement,
            "planning.monthly_plan_requested": self._start_monthly_plan,
            "planning.month_kit_requested": self._start_month_kit,
            "creative.production_requested": self._start_content_production,
            "creative.adaptation_production_requested": self._start_adaptation_production,
            "creative.video_requested": self._start_video_generation,
            "creative.video_project_make_requested": self._start_video_maker,
            "creative.clip_source_uploaded": self._start_clip_mine,
            "notices.digest.queued": self._start_approval_digest,
            "notices.daily_grow.queued": self._start_daily_grow_notice,
            "research.brand_scan_media_requested": self._start_brand_scan_media,
            "ai_search.check_requested": self._start_ai_search_check,
            "map_grid.check_requested": self._start_map_grid_check,
            "research.question_asked": self._start_research_question,
            "assistant.turn_requested": self._start_assistant_turn,
            "opportunities.suggestions_requested": self._start_opportunity_suggestion,
            "creative.note_run_requested": self._start_draft_notes,
            "creative.qa_team_requested": self._start_qa_team,
            "languages.translation_run_requested": self._start_translation_draft,
            "publishing.publication.scheduled": self._start_publish,
            "publishing.publication.rescheduled": self._start_publish,
            "publishing.publication.cancelled": self._signal_publish,
            "community.reply.requested": self._start_reply,
            "leads.crm_sync.requested": self._start_crm_sync,
            "reviews.reply.requested": self._start_review_reply,
            "listing.update.requested": self._start_listing_update,
            "publishing.change.requested": self._start_publication_change,
            "website.change.queued": self._start_site_change,
            "email.campaign.queued": self._start_email_campaign,
            "email.campaign.cancelled": self._signal_email_campaign,
            "email.test.queued": self._start_email_test,
            "community.triage_requested": self._start_community_triage,
            "whatsapp.assistant_requested": self._start_sales_assistant,
            "website.seo_suggestions_requested": self._start_seo_suggestion,
            "ads.review_requested": self._start_ad_review,
            "whatsapp.template.queued": self._start_whatsapp_template,
            "whatsapp.broadcast.queued": self._start_whatsapp_broadcast,
            "whatsapp.broadcast.cancelled": self._signal_whatsapp_broadcast,
            "ads.campaign.launch_requested": self._start_ad_campaign,
            "ads.decision.requested": self._start_ad_decision,
            "budget.spend_read": self._on_spend_read,
            "ads.budget_reached": self._start_budget_stop,
            "governance.pause.activated": self._start_campaign_pause,
            "governance.pause.platform_requested": self._start_campaign_pause,
        }

    async def deliver(self, event: OutboxEvent) -> None:
        await stream.publish(self._redis, event, self._maxlen)
        handler = self._handlers.get(event.event_type)
        if handler is None:
            return
        try:
            await handler(event)
        except (KeyError, TypeError, ValueError) as exc:
            # The event's own content does not make a request (a missing brand or field, a
            # value that is not an id or a date): the same every time it is tried.
            raise UndeliverableError(f"{type(exc).__name__}: {exc}") from exc
        except RPCError as exc:
            # Temporal refused the call itself as malformed; an outage or a timeout is
            # another status and is tried again with the batch.
            if exc.status != RPCStatusCode.INVALID_ARGUMENT:
                raise
            raise UndeliverableError(f"Temporal refused the request: {exc.message}") from exc

    async def _start_approval_wait(self, event: OutboxEvent) -> None:
        request = ApprovalWaitRequest(org_id=event.organization_id, approval_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the approval is decided
            await self._client.start_workflow(
                ApprovalWaitWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_data_export(self, event: OutboxEvent) -> None:
        request = DataExportRequest(org_id=event.organization_id, export_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # built already, or failed and recorded
            await self._client.start_workflow(
                DataExportWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_org_deletion(self, event: OutboxEvent) -> None:
        request = OrgDeletionRequest(org_id=event.organization_id, deletion_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # purged already, or cancelled and ended
            await self._client.start_workflow(
                OrgDeletionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_sign_in_release(self, event: OutboxEvent) -> None:
        raw = (event.data or {}).get("action_request_id")
        request = SignInReleaseRequest(
            org_id=event.organization_id,
            credential_id=event.entity_id,
            action_request_id=UUID(raw) if isinstance(raw, str) else None,
        )
        with suppress(WorkflowAlreadyStartedError):  # released already
            await self._client.start_workflow(
                SignInReleaseWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_web_capture(self, event: OutboxEvent) -> None:
        request = WebCaptureRequest(org_id=event.organization_id, capture_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # captured, refused or failed already
            await self._client.start_workflow(
                WebCaptureWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_site_read(self, event: OutboxEvent) -> None:
        request = SiteReadRequest(org_id=event.organization_id, site_read_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # read once already
            await self._client.start_workflow(
                SiteReadWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_site_audit(self, event: OutboxEvent) -> None:
        # The same finished read is scanned for the brand's profile (backlog 1.4.7).
        scan = BrandScanRequest(org_id=event.organization_id, site_read_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # scanned once already
            await self._client.start_workflow(
                BrandScanWorkflow.run,
                scan,
                id=scan.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
        request = SiteAuditRequest(org_id=event.organization_id, site_read_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # audited once already
            await self._client.start_workflow(
                SiteAuditWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_profile_draft(self, event: OutboxEvent) -> None:
        request = ProfileDraftRunRequest(org_id=event.organization_id, draft_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # drafted once already
            await self._client.start_workflow(
                ProfileDraftWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_business_draft(self, event: OutboxEvent) -> None:
        request = BusinessDraftRunRequest(org_id=event.organization_id, draft_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # drafted once already
            await self._client.start_workflow(
                BusinessDraftWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_prompt_refinement(self, event: OutboxEvent) -> None:
        request = PromptRefinementRunRequest(
            org_id=event.organization_id, refinement_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # started once already
            await self._client.start_workflow(
                PromptRefinementWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_trend_scout(self, event: OutboxEvent) -> None:
        request = TrendScoutRunRequest(org_id=event.organization_id, scout_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # started once already
            await self._client.start_workflow(
                TrendScoutWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_video_director(self, event: OutboxEvent) -> None:
        request = VideoDirectorRunRequest(org_id=event.organization_id, project_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # asked once already
            await self._client.start_workflow(
                VideoDirectorWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_radar_read(self, event: OutboxEvent) -> None:
        request = RadarReadRequest(org_id=event.organization_id, account_id=event.entity_id)
        # A running read is joined; a finished one may run again (each person's Read again).
        with suppress(WorkflowAlreadyStartedError):
            await self._client.start_workflow(
                RadarReadWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_monthly_plan(self, event: OutboxEvent) -> None:
        request = MonthlyPlanRunRequest(org_id=event.organization_id, plan_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # drafted once already
            await self._client.start_workflow(
                MonthlyPlanWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_month_kit(self, event: OutboxEvent) -> None:
        request = MonthKitRunRequest(org_id=event.organization_id, kit_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # drafted once already
            await self._client.start_workflow(
                MonthKitWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_content_production(self, event: OutboxEvent) -> None:
        request = ContentProductionRunRequest(
            org_id=event.organization_id, production_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # produced once already
            await self._client.start_workflow(
                ContentProductionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_brand_scan_media(self, event: OutboxEvent) -> None:
        request = BrandScanMediaRequest(
            org_id=event.organization_id, scan_id=event.entity_id, event_id=event.id
        )
        with suppress(WorkflowAlreadyStartedError):  # copied once already
            await self._client.start_workflow(
                BrandScanMediaWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_ai_search_check(self, event: OutboxEvent) -> None:
        request = AiSearchCheckRequest(org_id=event.organization_id, check_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # asked once already
            await self._client.start_workflow(
                AiSearchCheckWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_map_grid_check(self, event: OutboxEvent) -> None:
        request = MapGridCheckRequest(org_id=event.organization_id, check_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # ranked once already
            await self._client.start_workflow(
                MapGridCheckWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_approval_digest(self, event: OutboxEvent) -> None:
        request = ApprovalDigestRequest(org_id=event.organization_id, digest_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # sent, or settled, once already
            await self._client.start_workflow(
                ApprovalDigestWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_daily_grow_notice(self, event: OutboxEvent) -> None:
        request = DailyGrowNoticeRequest(org_id=event.organization_id, notice_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # sent, or settled, once already
            await self._client.start_workflow(
                DailyGrowNoticeWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_video_generation(self, event: OutboxEvent) -> None:
        request = VideoRunRequest(org_id=event.organization_id, job_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # made once already
            await self._client.start_workflow(
                VideoGenerationWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_video_maker(self, event: OutboxEvent) -> None:
        request = VideoMakerRequest(
            org_id=event.organization_id,
            project_id=event.entity_id,
            run=int((event.data or {}).get("run") or 1),
        )
        with suppress(WorkflowAlreadyStartedError):  # this run started already
            await self._client.start_workflow(
                VideoMakerWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_clip_mine(self, event: OutboxEvent) -> None:
        request = ClipMineRequest(
            org_id=event.organization_id,
            source_id=event.entity_id,
            run=int((event.data or {}).get("run") or 1),
        )
        with suppress(WorkflowAlreadyStartedError):  # this run started already
            await self._client.start_workflow(
                ClipMineWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_adaptation_production(self, event: OutboxEvent) -> None:
        request = AdaptationProductionRunRequest(
            org_id=event.organization_id, production_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # produced once already
            await self._client.start_workflow(
                AdaptationProductionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_research_question(self, event: OutboxEvent) -> None:
        request = ResearchQuestionRunRequest(
            org_id=event.organization_id, question_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # researched once already
            await self._client.start_workflow(
                ResearchQuestionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_assistant_turn(self, event: OutboxEvent) -> None:
        request = AssistantTurnRunRequest(org_id=event.organization_id, message_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # answered once already
            await self._client.start_workflow(
                AssistantTurnWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_opportunity_suggestion(self, event: OutboxEvent) -> None:
        request = OpportunitySuggestionRunRequest(
            org_id=event.organization_id, suggestion_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # analysed once already
            await self._client.start_workflow(
                OpportunitySuggestionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_draft_notes(self, event: OutboxEvent) -> None:
        request = DraftNotesRunRequest(org_id=event.organization_id, run_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # handled once already
            await self._client.start_workflow(
                DraftNotesWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_qa_team(self, event: OutboxEvent) -> None:
        request = QaTeamRunRequest(org_id=event.organization_id, run_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # handled once already
            await self._client.start_workflow(
                QaTeamWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_translation_draft(self, event: OutboxEvent) -> None:
        request = TranslationDraftRequest(org_id=event.organization_id, run_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # drafted once already
            await self._client.start_workflow(
                TranslationDraftWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_community_triage(self, event: OutboxEvent) -> None:
        request = CommunityTriageRequest(org_id=event.organization_id, triage_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # sorted once already
            await self._client.start_workflow(
                CommunityTriageWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_sales_assistant(self, event: OutboxEvent) -> None:
        request = SalesAssistantRequest(org_id=event.organization_id, answer_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # answered once already
            await self._client.start_workflow(
                SalesAssistantWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_seo_suggestion(self, event: OutboxEvent) -> None:
        request = SeoSuggestionRequest(org_id=event.organization_id, suggestion_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # proposed once already
            await self._client.start_workflow(
                SeoSuggestionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_ad_review(self, event: OutboxEvent) -> None:
        request = AdReviewRequest(org_id=event.organization_id, review_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # reviewed once already
            await self._client.start_workflow(
                AdReviewWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_publish(self, event: OutboxEvent) -> None:
        """Signal-with-start: a waiting run reads the publication again at once; otherwise a
        new run starts (after a held publication is rescheduled, say). Assisted
        publications are posted by people and have no run."""
        if event.data.get("mode", "api") != "api":
            return
        request = PublishRequest(org_id=event.organization_id, publication_id=event.entity_id)
        await self._client.start_workflow(
            PublishWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=self._queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            start_signal=PUBLICATION_CHANGED,
        )

    async def _start_reply(self, event: OutboxEvent) -> None:
        request = ReplyRequest(org_id=event.organization_id, reply_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the reply is settled
            await self._client.start_workflow(
                ReplyWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_crm_sync(self, event: OutboxEvent) -> None:
        request = CrmSyncRequest(org_id=event.organization_id, sync_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the sync is settled
            await self._client.start_workflow(
                CrmSyncWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_review_reply(self, event: OutboxEvent) -> None:
        request = ReviewReplyRequest(org_id=event.organization_id, reply_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the reply is settled
            await self._client.start_workflow(
                ReviewReplyWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_listing_update(self, event: OutboxEvent) -> None:
        request = ListingUpdateRequest(org_id=event.organization_id, update_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the change is settled
            await self._client.start_workflow(
                ListingUpdateWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_publication_change(self, event: OutboxEvent) -> None:
        request = PublicationChangeRequest(org_id=event.organization_id, change_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the change is settled
            await self._client.start_workflow(
                PublicationChangeWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_site_change(self, event: OutboxEvent) -> None:
        request = SiteChangeRequest(org_id=event.organization_id, change_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the change is settled
            await self._client.start_workflow(
                SiteChangeWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_email_campaign(self, event: OutboxEvent) -> None:
        request = EmailCampaignRequest(org_id=event.organization_id, campaign_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the campaign is settled
            await self._client.start_workflow(
                EmailCampaignWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_email_test(self, event: OutboxEvent) -> None:
        request = EmailTestSendRequest(org_id=event.organization_id, test_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the test is settled
            await self._client.start_workflow(
                EmailTestSendWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_whatsapp_broadcast(self, event: OutboxEvent) -> None:
        request = WhatsAppBroadcastRequest(
            org_id=event.organization_id, broadcast_id=event.entity_id
        )
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the broadcast is settled
            await self._client.start_workflow(
                WhatsAppBroadcastWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _signal_whatsapp_broadcast(self, event: OutboxEvent) -> None:
        request = WhatsAppBroadcastRequest(
            org_id=event.organization_id, broadcast_id=event.entity_id
        )
        await self._signal(request.workflow_id, WHATSAPP_BROADCAST_CHANGED)

    async def _start_whatsapp_template(self, event: OutboxEvent) -> None:
        request = WhatsAppTemplateRequest(org_id=event.organization_id, template_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the template is settled
            await self._client.start_workflow(
                WhatsAppTemplateWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_campaign_pause(self, event: OutboxEvent) -> None:
        if (event.data or {}).get("pause_platform") is not True:
            return
        request = CampaignPauseRequest(org_id=event.organization_id, pause_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already for this pause
            await self._client.start_workflow(
                CampaignPauseWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_budget_stop(self, event: OutboxEvent) -> None:
        request = BudgetStopRequest(org_id=event.organization_id, stop_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already for this stop
            await self._client.start_workflow(
                BudgetStopWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_ad_campaign(self, event: OutboxEvent) -> None:
        raw = (event.data or {}).get("launch")
        request = AdCampaignRequest(
            org_id=event.organization_id,
            campaign_id=event.entity_id,
            launch=raw if isinstance(raw, int) and raw >= 1 else 1,
        )
        with suppress(WorkflowAlreadyStartedError):  # it ran already: this launch is settled
            await self._client.start_workflow(
                AdCampaignWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _start_ad_decision(self, event: OutboxEvent) -> None:
        request = AdDecisionRequest(org_id=event.organization_id, decision_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the decision is settled
            await self._client.start_workflow(
                AdDecisionWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _on_spend_read(self, event: OutboxEvent) -> None:
        run = (event.data or {}).get("sync_run_id")
        if not isinstance(run, str):
            return
        outcomes = AdOutcomesRequest(
            org_id=event.organization_id,
            integration_account_id=event.entity_id,
            sync_run_id=UUID(run),
        )
        with suppress(WorkflowAlreadyStartedError):  # it ran already for this sync
            await self._client.start_workflow(
                AdOutcomesWorkflow.run,
                outcomes,
                id=outcomes.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )
        checks = SpendCheckRequest(
            org_id=event.organization_id,
            integration_account_id=event.entity_id,
            sync_run_id=UUID(run),
        )
        with suppress(WorkflowAlreadyStartedError):  # it ran already for this sync
            await self._client.start_workflow(
                SpendCheckWorkflow.run,
                checks,
                id=checks.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=RESTART_FAILED,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _signal_email_campaign(self, event: OutboxEvent) -> None:
        request = EmailCampaignRequest(org_id=event.organization_id, campaign_id=event.entity_id)
        await self._signal(request.workflow_id, EMAIL_CAMPAIGN_CHANGED)

    async def _signal_publish(self, event: OutboxEvent) -> None:
        request = PublishRequest(org_id=event.organization_id, publication_id=event.entity_id)
        await self._signal(request.workflow_id, PUBLICATION_CHANGED)

    async def _signal_org_deletion(self, event: OutboxEvent) -> None:
        request = OrgDeletionRequest(org_id=event.organization_id, deletion_id=event.entity_id)
        await self._signal(request.workflow_id, DELETION_CHANGED)

    async def _signal_approval_wait(self, event: OutboxEvent) -> None:
        request = ApprovalWaitRequest(org_id=event.organization_id, approval_id=event.entity_id)
        await self._signal(request.workflow_id, APPROVAL_DECIDED)
        waiting = waiting_on_approval(event)
        if waiting is not None:
            await self._signal(*waiting)

    def _account_sync(self, event: OutboxEvent) -> AccountSyncRequest:
        if event.brand_id is None:
            raise ValueError(f"integration event {event.id} has no brand")
        return AccountSyncRequest(
            org_id=event.organization_id, brand_id=event.brand_id, account_id=event.entity_id
        )

    async def _start_account_sync(self, event: OutboxEvent) -> None:
        """Signal-with-start: a running AccountSync plans again at once; otherwise a new run
        starts (also after an earlier run ended with a revoke)."""
        request = self._account_sync(event)
        await self._client.start_workflow(
            AccountSyncWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=self._queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            start_signal=ACCOUNT_CHANGED,
        )

    async def _start_backfill(self, event: OutboxEvent) -> None:
        """One sync of the window the event names (pages just tracked, backlog 6.3.2), run
        by the connector worker as the scheduled ones are. One run per event: the same
        window asked again later reads the pages tracked by then."""
        if event.brand_id is None:
            raise ValueError(f"integration event {event.id} has no brand")
        request = SyncRequest(
            org_id=event.organization_id,
            brand_id=event.brand_id,
            account_id=event.entity_id,
            resource=str(event.data["resource"]),
            window_start=date.fromisoformat(str(event.data["window_start"])),
            window_end=date.fromisoformat(str(event.data["window_end"])),
        )
        with suppress(WorkflowAlreadyStartedError):  # this event started it already
            await self._client.start_workflow(
                IntegrationSyncWorkflow.run,
                request,
                id=f"{request.workflow_id}:backfill:{event.id}",
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            )

    async def _start_notice_read(self, event: OutboxEvent) -> None:
        """A read at once of what Meta's webhook said changed (mos.integrations.meta_webhooks):
        the resource over the day before the change and its day, so a comment or message
        is in within seconds rather than at the next scheduled read. One run per notice;
        a repeated notice is never emitted again."""
        if event.brand_id is None:
            raise ValueError(f"integration event {event.id} has no brand")
        day = date.fromisoformat(str(event.data["day"]))
        request = SyncRequest(
            org_id=event.organization_id,
            brand_id=event.brand_id,
            account_id=event.entity_id,
            resource=str(event.data["resource"]),
            window_start=day - timedelta(days=1),
            window_end=day,
        )
        with suppress(WorkflowAlreadyStartedError):  # this event started it already
            await self._client.start_workflow(
                IntegrationSyncWorkflow.run,
                request,
                id=f"{request.workflow_id}:notice:{event.id}",
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            )

    async def _signal_account_sync(self, event: OutboxEvent) -> None:
        await self._signal(self._account_sync(event).workflow_id, ACCOUNT_CHANGED)

    async def _wake_graph(self, event: OutboxEvent) -> None:
        request = graph_to_wake(event)
        if request is None:
            return
        await self._client.start_workflow(
            TaskGraphWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=self._queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            start_signal=GRAPH_CHANGED,
        )

    async def _signal(self, workflow_id: str, name: str) -> None:
        """A run that is not there is fine: workflows read their state from Postgres."""
        try:
            await self._client.get_workflow_handle(workflow_id).signal(name)
        except RPCError as err:
            if err.status != RPCStatusCode.NOT_FOUND:
                raise


def waiting_on_approval(event: OutboxEvent) -> tuple[str, str] | None:
    """The workflow (its id and signal) that waits on a decided approval's request, so an
    approved or withdrawn reply, broadcast, post, paid campaign launch or ad decision is read
    at once rather than at its next poll. None for a request no workflow here polls for; that
    workflow reads Postgres anyway."""
    data = event.data or {}
    action = data.get("action_type")
    org = event.organization_id
    refs = data.get("refs")
    if isinstance(refs, dict):
        try:
            if action == "content.publish" and "publication_id" in refs:
                # The publication waiting on it reads the decision now, not at its next poll.
                publication = UUID(str(refs["publication_id"]))
                publish = PublishRequest(org_id=org, publication_id=publication)
                return publish.workflow_id, PUBLICATION_CHANGED
            if action in REPLY_ACTIONS and "reply_id" in refs:
                reply = ReplyRequest(org_id=org, reply_id=UUID(str(refs["reply_id"])))
                return reply.workflow_id, REPLY_CHANGED
            if action == "community.review_reply" and "reply_id" in refs:
                review = ReviewReplyRequest(org_id=org, reply_id=UUID(str(refs["reply_id"])))
                return review.workflow_id, REVIEW_REPLY_CHANGED
            if action == "whatsapp.broadcast" and "whatsapp_broadcast_id" in refs:
                broadcast = WhatsAppBroadcastRequest(
                    org_id=org, broadcast_id=UUID(str(refs["whatsapp_broadcast_id"]))
                )
                return broadcast.workflow_id, WHATSAPP_BROADCAST_CHANGED
        except ValueError:
            return None
    # A paid campaign: the AdDecision run of a decision, or the AdCampaign run of the launch
    # it belongs to (``launch`` in the request's target).
    target = data.get("target_ref")
    if not isinstance(target, dict):
        return None
    decision = target.get("ad_decision_id")
    if isinstance(decision, str):
        try:
            found = AdDecisionRequest(org_id=org, decision_id=UUID(decision))
        except ValueError:
            return None
        return found.workflow_id, AD_DECISION_CHANGED
    campaign, run = target.get("ad_campaign_id"), target.get("launch")
    if (
        action == "ads.create_campaign"
        and isinstance(campaign, str)
        and isinstance(run, int)
        and not isinstance(run, bool)
        and run >= 1
    ):
        try:
            launch = AdCampaignRequest(org_id=org, campaign_id=UUID(campaign), launch=run)
        except ValueError:
            return None
        return launch.workflow_id, AD_CAMPAIGN_CHANGED
    return None


def graph_to_wake(event: OutboxEvent) -> GraphRequest | None:
    """The TaskGraph an event should wake, or None. Only runs a graph claimed are woken
    (the event names it as ``driver``), never a run another workflow drives."""
    data = event.data or {}
    if event.event_type == "workflow.state_changed":
        instance: object = str(event.entity_id)
        wakes = data.get("from") in sm.HOLDS and data.get("to") not in sm.HOLDS | sm.TERMINAL
    elif event.event_type == "task.state_changed":
        instance = data.get("workflow_instance_id")
        wakes = data.get("to") in task_graph.WAKES_ON_TASK
    elif event.event_type == "task.created":
        instance = data.get("workflow_instance_id")
        wakes = True
    else:
        return None
    if not wakes or not isinstance(instance, str):
        return None
    try:
        instance_id = UUID(instance)
    except ValueError:
        return None
    if data.get("driver") != task_graph.graph_id(instance_id):
        return None
    return GraphRequest(org_id=event.organization_id, instance_id=instance_id)


def backoff(failures: int, poll_seconds: float) -> float:
    """Doubling waits after failures, capped; the normal poll interval otherwise."""
    if failures == 0:
        return poll_seconds
    return min(poll_seconds * 2.0**failures, MAX_BACKOFF_SECONDS)


async def run(settings: Settings, stop: asyncio.Event | None = None) -> None:
    """Relays until SIGTERM or SIGINT (or ``stop``). A full batch is followed at once by the
    next; otherwise the relay polls every ``outbox_poll_seconds``."""
    configure_logging(settings.resolved_log_format, settings.log_level)
    if stop is None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
    engine = create_async_engine(
        str(settings.relay_database_url), pool_pre_ping=True, hide_parameters=True
    )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    redis = Redis.from_url(str(settings.redis_url))
    relay = Relay(
        redis,
        await temporal.connect(settings),
        task_queue(settings, "orchestration"),
        settings.outbox_stream_maxlen,
    )
    failures = 0
    try:
        while not stop.is_set():
            try:
                relayed = await relay_batch(maker, relay.deliver, limit=settings.outbox_batch_size)
                failures = 0
            except Exception:  # every failure is retried; the batch stays pending
                failures += 1
                relayed = 0
                logger.exception("outbox relay batch failed", extra={"failures": failures})
            if relayed == settings.outbox_batch_size:
                continue
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), backoff(failures, settings.outbox_poll_seconds))
    finally:
        await redis.aclose()
        await engine.dispose()
