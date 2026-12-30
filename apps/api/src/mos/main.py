from collections.abc import Mapping

import httpx
from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from mos.academy.videos import GuideVideos
from mos.api.academy_routes import router as academy_router
from mos.api.ad_review_routes import router as ad_review_router
from mos.api.adaptation_production_routes import router as adaptation_production_router
from mos.api.adaptation_routes import router as adaptation_router
from mos.api.admin_routes import router as admin_router
from mos.api.admin_video_routes import router as admin_video_router
from mos.api.ads_routes import router as ads_router
from mos.api.agent_routes import router as agent_router
from mos.api.ai_search_routes import router as ai_search_router
from mos.api.alert_routes import router as alert_router
from mos.api.anomaly_routes import router as anomaly_router
from mos.api.assistant_routes import router as assistant_router
from mos.api.bi_routes import router as bi_router
from mos.api.booking_routes import public_router as booking_page_router
from mos.api.booking_routes import router as booking_router
from mos.api.brand_safety_routes import router as brand_safety_router
from mos.api.brand_scan_routes import router as brand_scan_router
from mos.api.brief_routes import router as brief_router
from mos.api.budget_planner_routes import router as budget_planner_router
from mos.api.budget_routes import router as budget_router
from mos.api.calendar_routes import router as calendar_router
from mos.api.campaign_routes import router as campaign_router
from mos.api.clip_mine_routes import router as clip_mine_router
from mos.api.commerce_routes import router as commerce_router
from mos.api.community_routes import router as community_router
from mos.api.company_sign_in_routes import router as company_sign_in_router
from mos.api.competitor_routes import router as competitor_router
from mos.api.contacts_routes import router as contacts_router
from mos.api.conversation_routes import router as conversation_router
from mos.api.creative_routes import router as creative_router
from mos.api.creator_routes import router as creator_router
from mos.api.customer_data_routes import router as customer_data_router
from mos.api.customer_group_routes import router as customer_group_router
from mos.api.data_rights_routes import router as data_rights_router
from mos.api.deps import mark_second_step_done
from mos.api.dip_routes import router as dip_router
from mos.api.draft_note_routes import router as draft_note_router
from mos.api.email_routes import router as email_router
from mos.api.experiment_routes import router as experiment_router
from mos.api.fan_photo_routes import router as fan_photo_router
from mos.api.fatigue_routes import router as fatigue_router
from mos.api.first_hello_routes import router as first_hello_router
from mos.api.format_routes import router as format_router
from mos.api.generated_video_routes import router as generated_video_router
from mos.api.giveaway_routes import public_router as giveaway_record_router
from mos.api.giveaway_routes import router as giveaway_router
from mos.api.governance_routes import router as governance_router
from mos.api.http_security import BodyLimitMiddleware, SecurityHeadersMiddleware
from mos.api.inbox_routes import router as inbox_router
from mos.api.ingest_routes import router as ingest_router
from mos.api.inspiration_routes import router as inspiration_router
from mos.api.integration_routes import router as integration_router
from mos.api.knowledge_routes import router as knowledge_router
from mos.api.language_routes import router as language_router
from mos.api.lead_routes import router as lead_router
from mos.api.learning_routes import router as learning_router
from mos.api.listing_routes import router as listing_router
from mos.api.loyalty_routes import router as loyalty_router
from mos.api.map_grid_routes import router as map_grid_router
from mos.api.marketing_review_routes import router as marketing_review_router
from mos.api.master_content_routes import router as master_content_router
from mos.api.measurement_routes import router as measurement_router
from mos.api.mention_routes import router as mention_router
from mos.api.meta_webhook_routes import router as meta_webhook_router
from mos.api.model_routes import router as model_router
from mos.api.month_kit_routes import router as month_kit_router
from mos.api.monthly_plan_routes import router as monthly_plan_router
from mos.api.notice_routes import router as notice_router
from mos.api.objective_routes import router as objective_router
from mos.api.opportunity_routes import router as opportunity_router
from mos.api.optimization_routes import router as optimization_router
from mos.api.page_refresh_routes import router as page_refresh_router
from mos.api.page_test_routes import router as page_test_router
from mos.api.payment_link_routes import public_router as payment_page_router
from mos.api.payment_link_routes import router as payment_link_router
from mos.api.photo_post_routes import router as photo_post_router
from mos.api.photoshoot_routes import router as photoshoot_router
from mos.api.plan_routes import router as plan_router
from mos.api.praise_routes import public_router as praise_wall_router
from mos.api.praise_routes import router as praise_router
from mos.api.production_routes import router as production_router
from mos.api.prompt_refinement_routes import router as prompt_refinement_router
from mos.api.publishing_routes import router as publishing_router
from mos.api.qa_routes import router as qa_router
from mos.api.query_page_routes import router as query_page_router
from mos.api.quiz_routes import public_router as quiz_page_router
from mos.api.quiz_routes import router as quiz_router
from mos.api.radar_routes import router as radar_router
from mos.api.recovery_routes import router as recovery_router
from mos.api.referral_routes import router as referral_router
from mos.api.report_routes import router as report_router
from mos.api.research_routes import router as research_router
from mos.api.review_ask_routes import router as review_ask_router
from mos.api.review_routes import router as review_router
from mos.api.role_routes import router as role_router
from mos.api.routes import router as api_router
from mos.api.sales_assistant_routes import router as sales_assistant_router
from mos.api.scheduled_task_routes import router as scheduled_task_router
from mos.api.search_query_routes import router as search_query_router
from mos.api.search_routes import router as search_router
from mos.api.season_routes import router as season_router
from mos.api.second_step_routes import me_router as second_step_me_router
from mos.api.second_step_routes import sign_in_router as second_step_sign_in_router
from mos.api.spend_check_routes import router as spend_check_router
from mos.api.stock_routes import keys_from as stock_keys_from
from mos.api.stock_routes import router as stock_router
from mos.api.strategy_routes import router as strategy_router
from mos.api.team_sharing_routes import router as team_sharing_router
from mos.api.tracked_link_routes import public_router as tracked_link_page_router
from mos.api.tracked_link_routes import router as tracked_link_router
from mos.api.trend_page_routes import router as trend_page_router
from mos.api.trend_routes import router as trend_router
from mos.api.two_step_routes import router as two_step_router
from mos.api.unsubscribe_routes import router as unsubscribe_router
from mos.api.usage_routes import router as usage_router
from mos.api.video_maker_routes import router as video_maker_router
from mos.api.video_routes import router as video_router
from mos.api.voc_routes import router as voc_router
from mos.api.website_routes import router as website_router
from mos.api.whatsapp_broadcast_routes import router as whatsapp_broadcast_router
from mos.api.whatsapp_routes import router as whatsapp_router
from mos.api.workflow_routes import router as workflow_router
from mos.connectors.oauth import configured_apps
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.stock import Library
from mos.core.config import Settings, get_settings
from mos.core.db import get_sessionmaker, limit_statement_time
from mos.core.errors import install_handlers
from mos.core.health import CheckFn, build_router
from mos.core.malware import Scanner, scanner_from_settings
from mos.core.observability import (
    RequestContextMiddleware,
    configure_logging,
    configure_tracing,
    drop_query_string,
    instrument_engine,
)
from mos.core.storage import ObjectStore, S3ObjectStore
from mos.creative.stock import libraries
from mos.iam.auth import TokenVerifier, Verifier, product_verifier, verifier_from_settings
from mos.iam.code_senders import Channel, CodeSender, build_senders
from mos.iam.company_sign_in import CompanyDirectory, build_company_directory
from mos.iam.second_step import SecondStep
from mos.iam.two_step import SecondFactors, build_second_factors
from mos.knowledge.embeddings import Embedder, embedder_from_settings
from mos.model_gateway.media import MediaGateway, build_media_gateway
from mos.outbox.stream import EventStream, reader_client
from mos.vault.keys import Sealer, build_sealer, build_secret_keyring

VERSION = "0.1.0"
QUIET_PATHS = frozenset({"/healthz", "/readyz"})


def documentation_urls(environment: str) -> tuple[str | None, str | None, str | None]:
    """Where FastAPI serves the route map (/openapi.json) and its pages (/docs, /redoc):
    local and CI only. Hosted, a signed-out visitor would get every route, admin ones
    included (security round, pub #6). The web API client is made from ``app.openapi()``
    (``python -m mos.cli openapi``), which needs none of these routes."""
    documented = environment not in {"staging", "production"}
    if not documented:
        return None, None, None
    return "/openapi.json", "/docs", "/redoc"


def create_app(
    settings: Settings | None = None,
    checks: dict[str, CheckFn] | None = None,
    *,
    verifier: Verifier | None = None,
    admin_verifier: TokenVerifier | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
    platform_maker: async_sessionmaker[AsyncSession] | None = None,
    store: ObjectStore | None = None,
    scanner: Scanner | None = None,
    embedder: Embedder | None = None,
    rate_limiter: RateLimiter | None = None,
    events: EventStream | None = None,
    sealer: Sealer | None = None,
    oauth_http: httpx.AsyncClient | None = None,
    media: MediaGateway | None = None,
    second_factors: SecondFactors | None = None,
    company_directory: CompanyDirectory | None = None,
    code_senders: Mapping[Channel, CodeSender] | None = None,
    stock_http: httpx.AsyncClient | None = None,
    places_http: httpx.AsyncClient | None = None,
    stock_libraries: Mapping[str, Library] | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.resolved_log_format, settings.log_level)
    configure_tracing(
        settings.environment,
        VERSION,
        settings.otel_exporter_otlp_endpoint,
        settings.otel_sample_ratio,
    )
    openapi_url, docs_url, redoc_url = documentation_urls(settings.environment)
    app = FastAPI(
        title="AI Marketing & Growth OS API",
        version=VERSION,
        openapi_url=openapi_url,
        docs_url=docs_url,
        redoc_url=redoc_url,
    )
    app.state.settings = settings
    app.state.verifier = verifier or product_verifier(settings)
    # Platform admin (backlog 1.7.1): its own audience and its own database role.
    app.state.admin_verifier = admin_verifier or verifier_from_settings(
        settings, settings.admin_audience
    )
    app.state.platform_sessionmaker = platform_maker or async_sessionmaker(
        create_async_engine(
            str(settings.platform_database_url), pool_pre_ping=True, hide_parameters=True
        ),
        expire_on_commit=False,
    )
    app.state.sessionmaker = maker or get_sessionmaker()
    # No statement of a request may hold its connection for longer than this.
    for served in (app.state.sessionmaker, app.state.platform_sessionmaker):
        if isinstance(bind := served.kw.get("bind"), AsyncEngine):
            limit_statement_time(bind, settings.api_statement_timeout_seconds)
    if isinstance(bind := app.state.sessionmaker.kw.get("bind"), AsyncEngine):
        instrument_engine(bind)
    app.state.store = store or S3ObjectStore.from_settings(settings)
    app.state.guide_videos = GuideVideos.from_settings(settings)
    # Image generation (backlog 4.2.4); None while no provider is chosen (OD-16).
    app.state.media = media or build_media_gateway(settings, ledger=app.state.sessionmaker)
    app.state.scanner = scanner or scanner_from_settings(
        settings.av_scanner, settings.clamd_host, settings.clamd_port
    )
    app.state.embedder = embedder or embedder_from_settings(
        settings.embedding_provider, settings.bedrock_region, settings.embedding_model_id
    )
    # Shared platform rate limits; the Redis client connects lazily on first use.
    app.state.rate_limiter = rate_limiter or RateLimiter(Redis.from_url(str(settings.redis_url)))
    # When own-screens sign-ins happened (mos.iam.sessions), for step-up.
    app.state.signin_redis = Redis.from_url(str(settings.redis_url))
    # Organization event streams for live updates; a separate client, because readers block.
    app.state.events = events or EventStream(
        reader_client(
            str(settings.redis_url), longest_block_seconds=settings.events_heartbeat_seconds
        )
    )
    # Platform sign-in: the API seals new sign-ins and never opens them (mos.vault).
    app.state.sealer = sealer or build_sealer(settings)
    # Keys we make ourselves (ingestion keys, customer reference keys; ADR-023): the API
    # seals and opens these, and KMS lets it unwrap nothing else.
    app.state.secret_keyring = build_secret_keyring(settings)
    app.state.oauth_apps = configured_apps(settings)
    app.state.sign_in_subject_key = settings.sign_in_subject_key
    app.state.oauth_http = oauth_http or httpx.AsyncClient(
        timeout=settings.oauth_timeout_seconds, follow_redirects=False
    )
    # Optional two-step sign-in: the person's authenticator factors (mos.iam.two_step).
    app.state.second_factors = second_factors or build_second_factors(settings)
    # Company sign-in (SSO) for the sign-in pop-up (mos.iam.company_sign_in).
    app.state.company_directory = company_directory or build_company_directory(settings)
    # The second step by app, text or WhatsApp code (mos.iam.second_step). The own sign-in
    # screens set second_step_done to mark the session once the code is right.
    app.state.second_step = SecondStep(
        app.state.sessionmaker,
        settings,
        code_senders if code_senders is not None else build_senders(settings),
        app.state.second_factors,
    )
    # Marks the own-screens session as past its second step (mos.api.deps).
    app.state.second_step_done = mark_second_step_done
    # Free stock libraries (backlog 4.3.4): the platform's keys; reads only.
    if settings.stock_twin and stock_libraries is None and stock_http is None:
        from mos.creative.stock_twin import TWIN_KEYS, StockWorld

        stock_libraries, stock_http = libraries(TWIN_KEYS), StockWorld().client()
    app.state.stock_libraries = (
        stock_libraries if stock_libraries is not None else libraries(stock_keys_from(settings))
    )
    app.state.stock_http = stock_http or httpx.AsyncClient(follow_redirects=False)
    # Map Grid's Google Places reads (find your business, who is ahead at a point).
    app.state.places_http = places_http or httpx.AsyncClient(follow_redirects=False)
    install_handlers(app)
    app.include_router(build_router(settings, checks))
    app.include_router(api_router)
    app.include_router(role_router)
    app.include_router(bi_router)
    app.include_router(objective_router)
    app.include_router(knowledge_router)
    app.include_router(creative_router)
    app.include_router(stock_router)
    app.include_router(generated_video_router)
    app.include_router(video_maker_router)
    app.include_router(clip_mine_router)
    app.include_router(photoshoot_router)
    app.include_router(photo_post_router)
    app.include_router(inspiration_router)
    app.include_router(prompt_refinement_router)
    app.include_router(brief_router)
    app.include_router(master_content_router)
    app.include_router(draft_note_router)
    app.include_router(production_router)
    app.include_router(adaptation_production_router)
    app.include_router(qa_router)
    app.include_router(publishing_router)
    app.include_router(community_router)
    app.include_router(review_router)
    app.include_router(inbox_router)
    app.include_router(customer_data_router)
    app.include_router(listing_router)
    app.include_router(competitor_router)
    app.include_router(ai_search_router)
    app.include_router(map_grid_router)
    app.include_router(voc_router)
    app.include_router(conversation_router)
    app.include_router(mention_router)
    app.include_router(fan_photo_router)
    app.include_router(sales_assistant_router)
    app.include_router(first_hello_router)
    app.include_router(contacts_router)
    app.include_router(lead_router)
    app.include_router(booking_router)
    app.include_router(season_router)
    app.include_router(alert_router)
    app.include_router(email_router)
    app.include_router(unsubscribe_router)
    app.include_router(website_router)
    app.include_router(whatsapp_router)
    app.include_router(whatsapp_broadcast_router)
    app.include_router(ads_router)
    app.include_router(ad_review_router)
    app.include_router(budget_router)
    app.include_router(notice_router)
    app.include_router(scheduled_task_router)
    app.include_router(assistant_router)
    app.include_router(spend_check_router)
    app.include_router(report_router)
    app.include_router(anomaly_router)
    app.include_router(dip_router)
    app.include_router(fatigue_router)
    app.include_router(commerce_router)
    app.include_router(ingest_router)
    app.include_router(optimization_router)
    app.include_router(experiment_router)
    app.include_router(page_test_router)
    app.include_router(creator_router)
    app.include_router(radar_router)
    app.include_router(learning_router)
    app.include_router(customer_group_router)
    app.include_router(referral_router)
    app.include_router(payment_link_router)
    app.include_router(payment_page_router)
    app.include_router(meta_webhook_router)
    app.include_router(booking_page_router)
    app.include_router(tracked_link_router)
    app.include_router(tracked_link_page_router)
    app.include_router(team_sharing_router)
    app.include_router(quiz_router)
    app.include_router(quiz_page_router)
    app.include_router(giveaway_router)
    app.include_router(giveaway_record_router)
    app.include_router(loyalty_router)
    app.include_router(recovery_router)
    app.include_router(review_ask_router)
    app.include_router(praise_router)
    app.include_router(praise_wall_router)
    app.include_router(budget_planner_router)
    app.include_router(marketing_review_router)
    app.include_router(language_router)
    app.include_router(academy_router)
    app.include_router(brand_safety_router)
    app.include_router(video_router)
    app.include_router(format_router)
    app.include_router(adaptation_router)
    app.include_router(research_router)
    app.include_router(brand_scan_router)
    app.include_router(opportunity_router)
    app.include_router(strategy_router)
    app.include_router(campaign_router)
    app.include_router(calendar_router)
    app.include_router(monthly_plan_router)
    app.include_router(month_kit_router)
    app.include_router(measurement_router)
    app.include_router(search_query_router)
    app.include_router(trend_router)
    app.include_router(page_refresh_router)
    app.include_router(query_page_router)
    app.include_router(trend_page_router)
    app.include_router(governance_router)
    app.include_router(integration_router)
    app.include_router(model_router)
    app.include_router(usage_router)
    app.include_router(workflow_router)
    app.include_router(two_step_router)
    app.include_router(company_sign_in_router)
    app.include_router(second_step_me_router)
    app.include_router(second_step_sign_in_router)
    app.include_router(data_rights_router)
    app.include_router(admin_router)
    app.include_router(admin_video_router)
    app.include_router(plan_router)
    app.include_router(search_router)
    app.include_router(agent_router)
    # Added first, so innermost: a refusal still carries the security headers and request id.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.api_max_body_bytes)
    app.add_middleware(
        SecurityHeadersMiddleware, hosted=settings.environment in {"staging", "production"}
    )
    app.add_middleware(RequestContextMiddleware, quiet_paths=QUIET_PATHS)
    FastAPIInstrumentor.instrument_app(
        app,
        excluded_urls="/healthz,/readyz",
        server_request_hook=drop_query_string,
        exclude_spans=["receive", "send"],
    )
    return app


app = create_app()
