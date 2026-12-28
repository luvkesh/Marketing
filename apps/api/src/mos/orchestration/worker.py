"""Worker processes: ``python -m mos.cli worker --pool <pool>`` (Temporal docs, "Run a Worker
process", read 2026-12-13: https://docs.temporal.io/develop/python/workers/run-worker-process).
"""

import asyncio
import signal
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from temporalio.client import Client
from temporalio.worker import Worker

from mos.ai_search import service as ai_search_service
from mos.connectors import ai_search as assistants
from mos.connectors.notices import (
    NoticeSender,
    SesSender,
    WhatsAppSender,
    sender_for,
    whatsapp_sender_for,
)
from mos.connectors.ratelimit import RateLimiter
from mos.core.config import Settings
from mos.core.db import get_sessionmaker
from mos.core.malware import Scanner, scanner_from_settings
from mos.core.storage import ObjectStore, S3ObjectStore
from mos.creative import videos
from mos.email.unsubscribe import MailConfig
from mos.integrations import credentials
from mos.integrations.credentials import CredentialAccess
from mos.integrations.service import TokenConfig
from mos.knowledge.documents import UploadLimits
from mos.knowledge.embeddings import embedder_from_settings
from mos.model_gateway.media import MediaGateway, build_media_gateway
from mos.model_gateway.service import build_gateway
from mos.model_gateway.transcription import Transcriber, build_transcriber
from mos.orchestration import client as temporal
from mos.orchestration.activities import (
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
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.ai_search import AiSearchActivities, AiSearchCheckWorkflow
from mos.orchestration.approval_digest import (
    ApprovalDigestActivities,
    ApprovalDigestWorkflow,
    DailyGrowNoticeWorkflow,
)
from mos.orchestration.clip_mine import ClipMineActivities, ClipMineWorkflow
from mos.orchestration.map_grid import MapGridActivities, MapGridCheckWorkflow
from mos.orchestration.queues import POOLS, Pool, task_queue
from mos.orchestration.site_media import BrandScanMediaActivities, BrandScanMediaWorkflow
from mos.orchestration.video import VideoActivities, VideoGenerationWorkflow
from mos.orchestration.video_maker import VideoMakerActivities, VideoMakerWorkflow
from mos.orchestration.workflows import (
    AccountSyncWorkflow,
    AdaptationProductionWorkflow,
    AdCampaignWorkflow,
    AdDecisionWorkflow,
    AdOutcomesWorkflow,
    AdReviewWorkflow,
    AgentTaskWorkflow,
    ApprovalWaitWorkflow,
    AssistantTurnWorkflow,
    AuditChainVerifyWorkflow,
    AuditRetentionWorkflow,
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
    LeadHuntsWorkflow,
    ListingUpdateWorkflow,
    MonthKitWorkflow,
    MonthlyPlanWorkflow,
    OpportunitySuggestionWorkflow,
    OrderReadingsWorkflow,
    OrgDeletionWorkflow,
    ProfileDraftWorkflow,
    PromptRefinementWorkflow,
    PublicationChangeWorkflow,
    PublishWorkflow,
    QaTeamWorkflow,
    RadarReadWorkflow,
    RecoveryWorkflow,
    ReplyWorkflow,
    ResearchQuestionWorkflow,
    ReviewReplyWorkflow,
    SalesAssistantWorkflow,
    ScheduledTasksWorkflow,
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
    WeeklyReviewWorkflow,
    WhatsAppBroadcastWorkflow,
    WhatsAppTemplateWorkflow,
)
from mos.research.fetch import PageFetcher

# In-flight activities get this long to finish when a worker is stopped (deploys).
SHUTDOWN_GRACE = timedelta(seconds=60)


@dataclass(frozen=True)
class Dependencies:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None
    # The agents pool only: the model gateway and the embedder for knowledge search.
    agents: AgentServices | None = None
    # Waits between agent attempts while the model is unavailable (tests shorten them).
    agent_backoff: Callable[[int], timedelta] | None = None
    # The connectors pool only: opens sign-ins for platform calls (mos.vault).
    credentials: CredentialAccess | None = None
    # The orchestration pool only: purges deleted organizations (its own database role),
    # and removes their event streams.
    purge_maker: async_sessionmaker[AsyncSession] | None = None
    events: Redis | None = None
    # The orchestration pool only: checks every organization's audit chain (read-only role).
    auditor_maker: async_sessionmaker[AsyncSession] | None = None
    # The connectors pool only: fetches public web pages for research (mos.research.fetch).
    fetcher: PageFetcher | None = None
    # The connectors pool only: signs and redeems execution tokens (publishing).
    tokens: TokenConfig | None = None
    # The connectors pool only: unsubscribe links for email (mos.email.unsubscribe).
    mail: MailConfig | None = None
    # The connectors pool only: the platform's own sender of notices to a team (the daily
    # approval digest, mos.connectors.notices). None: no sender is set up.
    notices: NoticeSender | None = None
    # The same for WhatsApp: the product's own number (backlog I.1.4).
    whatsapp_notices: NoticeSender | None = None
    # The agents pool only: the media gateway (video jobs, OD-16) and limits for the made
    # video's checks. The malware scanner: the agents pool (made media) and the connectors
    # pool (pictures copied from a brand's site).
    media: MediaGateway | None = None
    scanner: Scanner | None = None
    video_limits: UploadLimits | None = None
    # The agents pool only: hears a long video's words for Clip Mine, and the asset bucket
    # it reads them from.
    listener: Transcriber | None = None
    bucket: str = ""
    # The connectors pool only: the platform's keys for the AI assistants it asks.
    ai_search_keys: assistants.Keys | None = None
    ai_search_http: httpx.AsyncClient | None = None
    # The connectors pool only: the platform's Google Places API key (Map Grid).
    places_key: SecretStr | None = None


def registrations(pool: Pool, deps: Dependencies) -> tuple[list[type], list[Any]]:
    """The workflows and activities each pool runs. Every worker on a task queue must
    register the same types."""
    if pool == "orchestration":
        review = ReviewActivities(deps.maker)
        waits = ApprovalActivities(deps.maker)
        graph = GraphActivities(deps.maker)
        accounts = AccountSyncActivities(deps.maker)
        export = ExportActivities(deps.maker, deps.store)
        deletions = DeletionActivities(deps.maker, deps.store, deps.purge_maker, deps.events)
        audits = AuditActivities(deps.auditor_maker)
        captures = CaptureActivities(deps.maker, deps.store)
        site_reads = SiteReadActivities(deps.maker)
        site_audits = SiteAuditActivities(deps.maker, deps.store)
        plans = MonthlyPlanActivities(deps.maker)
        kits = MonthKitActivities(deps.maker)
        productions = ContentProductionActivities(deps.maker)
        adapting = AdaptationProductionActivities(deps.maker)
        questions = ResearchQuestionActivities(deps.maker)
        turns = AssistantTurnActivities(deps.maker)
        suggestions = OpportunitySuggestionActivities(deps.maker)
        note_edits = DraftNotesActivities(deps.maker)
        qa_teams = QaTeamActivities(deps.maker)
        translations = TranslationDraftActivities(deps.maker)
        drafts = ProfileDraftActivities(deps.maker)
        business = BusinessDraftActivities(deps.maker)
        scouts = TrendScoutActivities(deps.maker)
        directors = VideoDirectorActivities(deps.maker)
        refinements = PromptRefinementActivities(deps.maker)
        publish_checks = PublishCheckActivities(deps.maker)
        reply_checks = ReplyCheckActivities(deps.maker)
        crm_sync_checks = CrmSyncCheckActivities(deps.maker)
        review_reply_checks = ReviewReplyCheckActivities(deps.maker)
        listing_update_checks = ListingUpdateCheckActivities(deps.maker)
        change_checks = ChangeCheckActivities(deps.maker)
        site_change_checks = SiteChangeCheckActivities(deps.maker)
        campaign_checks = EmailCampaignCheckActivities(deps.maker)
        test_checks = EmailTestSendCheckActivities(deps.maker)
        triages = CommunityTriageActivities(deps.maker)
        sales_assistants = SalesAssistantActivities(deps.maker)
        seo_runs = SeoSuggestionActivities(deps.maker)
        ad_reviews = AdReviewActivities(deps.maker)
        template_checks = WhatsAppTemplateCheckActivities(deps.maker)
        broadcast_checks = WhatsAppBroadcastCheckActivities(deps.maker)
        launch_checks = AdCampaignCheckActivities(deps.maker)
        decision_checks = AdDecisionCheckActivities(deps.maker)
        outcomes = AdOutcomesActivities(deps.maker)
        spend_checks = SpendCheckActivities(deps.maker)
        scheduled = ScheduledTaskActivities(deps.maker)
        recovery = RecoveryActivities(deps.maker)
        gave_up = GaveUpActivities(deps.maker)
        order_readings = OrderReadingActivities(deps.maker, deps.store)
        lead_hunts = LeadHuntActivities(deps.maker, deps.store)
        workflows: list[type] = [
            AccountSyncWorkflow,
            IntegrationSyncWorkflow,
            AgentTaskWorkflow,
            WeeklyReviewWorkflow,
            ApprovalWaitWorkflow,
            TaskGraphWorkflow,
            DataExportWorkflow,
            OrgDeletionWorkflow,
            AuditChainVerifyWorkflow,
            AuditRetentionWorkflow,
            SignInReleaseWorkflow,
            WebCaptureWorkflow,
            SiteReadWorkflow,
            SiteAuditWorkflow,
            BrandScanWorkflow,
            MonthlyPlanWorkflow,
            MonthKitWorkflow,
            ContentProductionWorkflow,
            AdaptationProductionWorkflow,
            ResearchQuestionWorkflow,
            AssistantTurnWorkflow,
            OpportunitySuggestionWorkflow,
            DraftNotesWorkflow,
            QaTeamWorkflow,
            TranslationDraftWorkflow,
            ProfileDraftWorkflow,
            BusinessDraftWorkflow,
            TrendScoutWorkflow,
            VideoDirectorWorkflow,
            RadarReadWorkflow,
            PromptRefinementWorkflow,
            PublishWorkflow,
            ReplyWorkflow,
            CrmSyncWorkflow,
            ReviewReplyWorkflow,
            ListingUpdateWorkflow,
            PublicationChangeWorkflow,
            SiteChangeWorkflow,
            EmailCampaignWorkflow,
            EmailTestSendWorkflow,
            CommunityTriageWorkflow,
            SalesAssistantWorkflow,
            SeoSuggestionWorkflow,
            AdReviewWorkflow,
            WhatsAppTemplateWorkflow,
            WhatsAppBroadcastWorkflow,
            AdCampaignWorkflow,
            AdDecisionWorkflow,
            AdOutcomesWorkflow,
            SpendCheckWorkflow,
            BudgetStopWorkflow,
            CampaignPauseWorkflow,
            ScheduledTasksWorkflow,
            RecoveryWorkflow,
            OrderReadingsWorkflow,
            LeadHuntsWorkflow,
            VideoGenerationWorkflow,
            VideoMakerWorkflow,
            ClipMineWorkflow,
            ApprovalDigestWorkflow,
            DailyGrowNoticeWorkflow,
            BrandScanMediaWorkflow,
            AiSearchCheckWorkflow,
            MapGridCheckWorkflow,
        ]
        return workflows, [
            review.prepare,
            review.add_review,
            review.apply_review,
            review.finish,
            waits.check,
            waits.expire,
            graph.step,
            accounts.plan,
            accounts.review,
            export.build,
            export.fail,
            deletions.check,
            deletions.purge,
            deletions.expire_retention,
            audits.verify,
            captures.fail,
            site_reads.finish,
            site_reads.fail,
            site_audits.run,
            plans.prepare,
            plans.check,
            plans.decide,
            plans.fail,
            kits.prepare,
            kits.strategy,
            kits.calendar,
            kits.finish,
            kits.fail,
            productions.prepare,
            productions.written,
            productions.reviewed,
            productions.fail,
            adapting.prepare,
            adapting.written,
            adapting.reviewed,
            adapting.fail,
            questions.prepare,
            questions.record,
            questions.fail,
            turns.fail,
            suggestions.prepare,
            suggestions.record,
            suggestions.fail,
            note_edits.prepare,
            note_edits.record,
            note_edits.fail,
            qa_teams.prepare,
            qa_teams.reviewed,
            qa_teams.fail,
            translations.prepare,
            translations.record,
            translations.fail,
            triages.prepare,
            triages.record,
            triages.fail,
            sales_assistants.prepare,
            sales_assistants.record,
            sales_assistants.fail,
            seo_runs.prepare,
            seo_runs.record,
            seo_runs.fail,
            ad_reviews.prepare,
            ad_reviews.record,
            ad_reviews.fail,
            drafts.prepare,
            drafts.record,
            drafts.fail,
            business.prepare,
            business.record,
            business.fail,
            scouts.prepare,
            scouts.record,
            scouts.fail,
            directors.prepare,
            directors.record,
            directors.fail,
            refinements.prepare,
            refinements.record,
            refinements.fail,
            publish_checks.check,
            reply_checks.check,
            crm_sync_checks.check,
            review_reply_checks.check,
            listing_update_checks.check,
            change_checks.check,
            site_change_checks.check,
            campaign_checks.check,
            test_checks.check,
            template_checks.check,
            broadcast_checks.check,
            launch_checks.check,
            decision_checks.check,
            outcomes.evaluate,
            spend_checks.run,
            spend_checks.budgets,
            scheduled.due,
            scheduled.claim,
            scheduled.run,
            scheduled.fail,
            recovery.due,
            gave_up.record,
            order_readings.due,
            order_readings.round,
            lead_hunts.due,
            lead_hunts.round,
        ]
    if pool == "agents":
        agent_activities: list[Any] = []
        if deps.agents is not None:
            agents = AgentActivities(deps.maker, deps.agents)
            assistant = AssistantActivities(deps.maker, deps.agents)
            if deps.agent_backoff is not None:
                agents.backoff = deps.agent_backoff
                assistant.backoff = deps.agent_backoff(1)
            agent_activities = [agents.run_task, assistant.run_turn]
        elif deps.media is None:
            raise ValueError("the agents pool needs the model gateway and an embedder")
        made = VideoActivities(
            deps.maker,
            deps.store,
            deps.media,
            deps.scanner,
            deps.video_limits or UploadLimits(videos.MAX_VIDEO_BYTES, 600),
        )
        maker = VideoMakerActivities(
            deps.maker,
            deps.store,
            deps.media,
            deps.scanner,
            deps.video_limits or UploadLimits(videos.MAX_VIDEO_BYTES, 600),
        )
        mined = ClipMineActivities(
            deps.maker,
            deps.store,
            deps.scanner,
            deps.listener,
            deps.bucket,
            deps.video_limits or UploadLimits(videos.MAX_VIDEO_BYTES, 600),
        )
        pictures = BrandScanMediaActivities(
            deps.maker,
            deps.store,
            scanner=deps.scanner,
            limits=deps.video_limits or UploadLimits(videos.MAX_VIDEO_BYTES, 600),
        )
        return [], [
            *agent_activities,
            pictures.verify,
            made.start,
            made.state,
            made.finish,
            made.verify,
            made.fail,
            made.discard,
            maker.stills,
            maker.verify,
            maker.voice_overs,
            maker.clips,
            maker.clips_state,
            maker.start_cutting,
            maker.cut,
            maker.cut_kept,
            maker.finish,
            maker.fail,
            mined.check,
            mined.listen,
            mined.heard,
            mined.prepare,
            mined.record,
            mined.to_cut,
            mined.cut,
            mined.verify,
            mined.kept,
            mined.finish,
            mined.fail,
        ]
    sync = SyncActivities(deps.maker, deps.store, deps.limiter, deps.credentials)
    release = ReleaseActivities(deps.maker, deps.credentials)
    pages = CaptureActivities(deps.maker, deps.store, deps.fetcher)
    sites = SiteReadActivities(deps.maker, deps.fetcher, deps.store)
    brand_scans = BrandScanActivities(deps.maker, deps.store, deps.fetcher, deps.scanner)
    site_pictures = BrandScanMediaActivities(deps.maker, deps.store, deps.fetcher)
    visibility = AiSearchActivities(
        deps.maker, deps.ai_search_keys or assistants.Keys(), deps.ai_search_http
    )
    map_grid = MapGridActivities(deps.maker, deps.places_key, deps.ai_search_http)
    publish = PublishActivities(deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials)
    reply = ReplyActivities(deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials)
    crm_sync = CrmSyncActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    review_reply = ReviewReplyActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    listing_update = ListingUpdateActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    change = ChangeActivities(deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials)
    site_change = SiteChangeActivities(
        deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials
    )
    campaigns = EmailCampaignActivities(
        deps.maker, deps.store, deps.limiter, deps.tokens, deps.mail, deps.credentials
    )
    tests = EmailTestSendActivities(deps.maker, deps.store, deps.limiter, deps.tokens, deps.mail)
    templates = WhatsAppTemplateActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    digests = ApprovalDigestActivities(
        deps.maker, deps.store, deps.tokens, deps.notices, deps.whatsapp_notices
    )
    broadcasts = WhatsAppBroadcastActivities(
        deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials
    )
    launches = AdCampaignActivities(
        deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials
    )
    campaign_pauses = CampaignPauseActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    budget_stops = BudgetStopActivities(deps.maker, deps.store, deps.limiter, deps.tokens)
    recovery = RecoveryActivities(deps.maker, deps.credentials)
    radar_reads = RadarReadActivities(deps.maker, deps.limiter, deps.credentials)
    decided = AdDecisionActivities(
        deps.maker, deps.store, deps.limiter, deps.tokens, deps.credentials
    )
    return [], [
        sync.sync,
        release.release,
        pages.capture,
        sites.discover,
        brand_scans.run,
        site_pictures.fetch,
        visibility.waiting,
        visibility.ask,
        visibility.finish,
        map_grid.rank,
        map_grid.finish,
        publish.attempt,
        reply.attempt,
        crm_sync.attempt,
        review_reply.attempt,
        listing_update.attempt,
        change.attempt,
        site_change.attempt,
        campaigns.batch,
        tests.send,
        templates.attempt,
        digests.send,
        digests.send_daily,
        broadcasts.batch,
        launches.attempt,
        campaign_pauses.round,
        budget_stops.round,
        decided.attempt,
        recovery.round,
        radar_reads.read,
    ]


def build_worker(
    client: Client,
    settings: Settings,
    pool: Pool,
    deps: Dependencies,
    *,
    queue: str | None = None,
) -> Worker:
    workflows, activities = registrations(pool, deps)
    return Worker(
        client,
        task_queue=queue or task_queue(settings, pool),
        workflows=workflows,
        activities=activities,
        max_concurrent_activities=POOLS[pool].max_concurrent_activities,
        graceful_shutdown_timeout=SHUTDOWN_GRACE,
    )


def _notice_sender(settings: Settings) -> NoticeSender | None:
    found = settings.notice_sender
    ses = SesSender(found[0], found[1], found[2], found[3]) if found is not None else None
    return sender_for(settings.environment, ses)


def _whatsapp_notice_sender(settings: Settings) -> NoticeSender | None:
    found = settings.notice_whatsapp
    whatsapp = WhatsAppSender(*found) if found is not None else None
    return whatsapp_sender_for(settings.environment, whatsapp)


async def run(settings: Settings, pool: Pool) -> None:
    """Runs until SIGTERM or SIGINT, then drains in-flight work."""
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    agents = None
    media = None
    listener = None
    scanner = None
    if pool == "agents":
        embedder = embedder_from_settings(
            settings.embedding_provider, settings.bedrock_region, settings.embedding_model_id
        )
        agents = AgentServices(build_gateway(settings, ledger=maker), embedder, store)
        media = build_media_gateway(settings, ledger=maker)
        listener = build_transcriber(settings)
    if pool in ("agents", "connectors"):
        scanner = scanner_from_settings(
            settings.av_scanner, settings.clamd_host, settings.clamd_port
        )
    redis = Redis.from_url(str(settings.redis_url))
    purge_maker = auditor_maker = None
    if pool == "orchestration":
        purge_engine = create_async_engine(
            str(settings.purge_database_url), pool_pre_ping=True, hide_parameters=True
        )
        purge_maker = async_sessionmaker(purge_engine, expire_on_commit=False)
        auditor_engine = create_async_engine(
            str(settings.auditor_database_url), pool_pre_ping=True, hide_parameters=True
        )
        auditor_maker = async_sessionmaker(auditor_engine, expire_on_commit=False)
    deps = Dependencies(
        maker=maker,
        store=store,
        limiter=RateLimiter(redis),
        agents=agents,
        purge_maker=purge_maker,
        auditor_maker=auditor_maker,
        events=redis if pool == "orchestration" else None,
        # Only the connector worker can open sign-ins (and, in AWS, only its role can
        # unwrap them).
        credentials=credentials.worker_access(settings) if pool == "connectors" else None,
        fetcher=(
            PageFetcher(allow_private=settings.research_fetch_allow_private)
            if pool == "connectors"
            else None
        ),
        tokens=(
            TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
            if pool == "connectors"
            else None
        ),
        mail=(
            MailConfig(settings.unsubscribe_base, settings.unsubscribe_token_key)
            if pool == "connectors"
            else None
        ),
        notices=_notice_sender(settings) if pool == "connectors" else None,
        whatsapp_notices=_whatsapp_notice_sender(settings) if pool == "connectors" else None,
        media=media,
        listener=listener,
        bucket=settings.s3_bucket,
        scanner=scanner,
        video_limits=UploadLimits(
            max(settings.upload_max_bytes, videos.MAX_VIDEO_BYTES), settings.upload_url_ttl_seconds
        ),
        ai_search_keys=ai_search_service.keys_from(settings) if pool == "connectors" else None,
        ai_search_http=httpx.AsyncClient() if pool == "connectors" else None,
        places_key=settings.google_places_api_key if pool == "connectors" else None,
    )
    client = await temporal.connect(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with build_worker(client, settings, pool, deps):
        await stop.wait()
