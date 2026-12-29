import hmac
from decimal import Decimal
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process configuration, read from environment variables prefixed with ``MOS_``."""

    model_config = SettingsConfigDict(env_prefix="MOS_", env_file=".env", extra="ignore")

    environment: Literal["local", "ci", "staging", "production"] = "local"
    # Application role: DML only, subject to row-level security.
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos_app_user:mos_app@localhost:5432/mos"),
    )
    # Schema owner: used only by migrations and bootstrap.
    migration_database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos:mos@localhost:5432/mos"),
    )
    # Outbox relay: its own role (mos_relay), which reads every organization's events and
    # marks them relayed, and nothing else.
    relay_database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos_relay_user:mos_relay@localhost:5432/mos"),
    )
    # Purging deleted organizations: its own role (mos_purge), which may read and delete
    # tenant rows (RLS still scopes it to one organization) and nothing else. Only the
    # orchestration worker uses it.
    purge_database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos_purge_user:mos_purge@localhost:5432/mos"),
    )
    # Platform admin API (backlog 1.7.1): its own role (mos_platform), which reads
    # organizations across tenants and suspends or resumes them, and nothing else.
    platform_database_url: PostgresDsn = Field(
        default=PostgresDsn(
            "postgresql+asyncpg://mos_platform_user:mos_platform@localhost:5432/mos"
        ),
    )
    # Audit chain verification (backlog 1.2.6): its own role (mos_auditor), which reads the
    # organization list and every audit event, and nothing else. The orchestration worker
    # runs the check on a Temporal schedule every ``audit_verify_interval_hours``.
    auditor_database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://mos_auditor_user:mos_auditor@localhost:5432/mos"),
    )
    audit_verify_interval_hours: int = Field(default=24, ge=1, le=168)
    # How often the scheduled task runner looks for tasks that are due (mos.scheduled_tasks).
    scheduled_tasks_interval_minutes: int = Field(default=5, ge=1, le=60)
    # How often the booking recovery sender looks for follow-ups due (mos.recovery.sending).
    recovery_interval_minutes: int = Field(default=15, ge=1, le=60)
    # How often Results' daily readings of the brand's orders are brought up to date.
    order_readings_interval_hours: int = Field(default=3, ge=1, le=24)
    # How often comments are read between scheduled rounds while a brand has First Hello on
    # (AccountSync fast reads): the most a new comment waits before First Hello sees it.
    first_hello_read_seconds: int = Field(default=120, ge=30, le=3_600)
    # How often Lead Hunter reads new comments, messages and sign-ups and sends follow-up
    # alerts that are due.
    lead_hunts_interval_minutes: int = Field(default=15, ge=1, le=60)
    # Decision scoring (backlog 8.2.2): how much a candidate must beat keeping a campaign as
    # it is by (in weighted standard errors), in two evaluations in a row, to be proposed.
    optimization_switch_margin: Decimal = Field(default=Decimal("1.0"), ge=0, le=100)
    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/0"))
    # Requests per signed-in subject (backlog 9.6.2): a token bucket of ``api_rate_limit_burst``
    # requests refilled at ``api_rate_limit_per_minute``; 0 per minute turns the limit off
    # (only for a load test run). Over the limit: 429 with Retry-After.
    api_rate_limit_per_minute: int = Field(default=600, ge=0, le=100_000)
    api_rate_limit_burst: int = Field(default=600, ge=1, le=100_000)
    # The longest one SQL statement of an API request may run before Postgres cancels it
    # (the request is answered 503 ``query_timeout``); 0 turns the limit off. Workers and
    # command-line jobs are not limited: their activities carry their own time limits.
    api_statement_timeout_seconds: float = Field(default=30.0, ge=0, le=600)
    # The largest request body the API reads (413 ``body_too_large`` beyond it). The largest
    # legitimate bodies are imports of 2 MB of text; 0 turns the limit off.
    api_max_body_bytes: int = Field(default=8 * 1024 * 1024, ge=0)
    outbox_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    outbox_batch_size: int = Field(default=100, ge=1, le=1000)
    # Entries kept in each organization's event stream (trimmed approximately).
    outbox_stream_maxlen: int = Field(default=10_000, ge=100)
    # Live updates (server-sent events): how long one connection lives before the browser
    # reconnects (and is authorized again), and how often an idle one sends a comment.
    events_stream_seconds: int = Field(default=300, ge=1, le=3600)
    events_heartbeat_seconds: int = Field(default=15, ge=1, le=60)
    dependency_timeout_seconds: float = 2.0
    # OIDC (provider-agnostic; OD-06). Unset issuer = authentication disabled (all 401).
    auth_issuer: str | None = None
    auth_audience: str = "mos-api"
    auth_jwks_url: str | None = None
    # Local/CI only: HS256 tokens signed with this secret. Refused in staging/production.
    auth_dev_secret: SecretStr | None = None
    # MFA step-up (mos.iam.step_up): how recent the sign-in must be for a sensitive change,
    # and the acr or amr values that count as a second factor for the chosen provider.
    step_up_max_age_seconds: int = Field(default=300, ge=30, le=3600)
    # Platform admin: tokens for this audience only (a separate OIDC client from the product's,
    # so product tokens never reach the admin API and admin tokens never reach the product),
    # from these subjects only (empty: nobody), signed in with a second factor at most this
    # long ago.
    admin_audience: str = "mos-admin"
    platform_admin_subjects: tuple[str, ...] = ()
    admin_session_max_age_seconds: int = Field(default=3600, ge=60, le=43_200)
    step_up_acr_values: tuple[str, ...] = ()
    step_up_amr_values: tuple[str, ...] = ("mfa",)
    # Set only when the provider itself refuses any sign-in without a second factor and its
    # tokens carry no amr/acr (WorkOS AuthKit with Required MFA): a recent sign-in then
    # counts as one. The web app always asks for a fresh sign-in before a sensitive change.
    step_up_provider_requires_mfa: bool = False
    # The same for the own sign-in screens' WorkOS environment alone (its session tokens):
    # set when that environment's two-step sign-in is Required (the local and CI WorkOS twin
    # by default) while other sign-ins on this API (the local dev sign-in) still have to show
    # their factor. With MOS_SECOND_STEP=own a session counts anyway: the API lets it through
    # only once its own second step was passed (mos.api.deps.get_step_up).
    auth_session_requires_mfa: bool = False
    # Two-step sign-in in Preferences (mos.iam.two_step): where people's authenticator
    # factors live, to show that it is on and to reset it for a new phone. "workos" uses the
    # WorkOS API with MOS_WORKOS_API_KEY; "local" keeps them in memory for local and CI runs
    # and is refused elsewhere; "none" hides the card.
    two_step_provider: Literal["none", "workos", "local"] = "none"
    workos_api_key: SecretStr | None = None
    workos_api_url: str = "https://api.workos.com"
    # Company sign-in (single sign-on, mos.iam.company_sign_in): which work email domains
    # sign in through their company's own identity provider. "workos" reads WorkOS
    # organizations and SSO connections with MOS_WORKOS_API_KEY; "local" treats the listed
    # domains as company domains for local and CI runs and is refused elsewhere; "none"
    # leaves only the usual sign-in.
    company_sign_in_provider: Literal["none", "workos", "local"] = "none"
    company_sign_in_local_domains: tuple[str, ...] = ()
    # The app's own sign-in screens (the WorkOS API with our UI, owner 2026-12-20): the WorkOS
    # environment's client id. Set, the product API also accepts WorkOS session tokens
    # (mos.iam.auth.SessionTokenVerifier) for the same people as the hosted sign-in's.
    auth_session_client_id: str | None = None
    # Who asks for the second step at sign-in (mos.iam.second_step). "provider": the sign-in
    # provider does (WorkOS MFA Required, app codes only). "own": this app does, on its own
    # sign-in screens, with the method each person picks (app, text or WhatsApp code).
    second_step: Literal["provider", "own"] = "provider"
    # Text codes: "aws" sends through AWS End User Messaging SMS in second_step_sms_region
    # from second_step_sms_origination; "local" keeps them in memory (local and CI only).
    # Indian numbers need the DLT entity and template ids, and second_step_sms_text must be
    # the registered template's text exactly, with {code} where the code goes.
    second_step_sms: Literal["none", "aws", "local"] = "none"
    second_step_sms_region: str = "ap-south-1"
    second_step_sms_origination: str | None = None
    second_step_sms_configuration_set: str | None = None
    second_step_sms_entity_id: str | None = None
    second_step_sms_template_id: str | None = None
    second_step_sms_text: str = (
        "{code} is your AutoGrow X sign-in code. It expires in 10 minutes. Do not share it."
    )
    # WhatsApp codes: "meta" sends an approved authentication template (copy-code button)
    # from the app's own WhatsApp Business number through the Cloud API.
    second_step_whatsapp: Literal["none", "meta", "local"] = "none"
    second_step_whatsapp_phone_number_id: str | None = None
    second_step_whatsapp_token: SecretStr | None = None
    second_step_whatsapp_template: str = "sign_in_code"
    second_step_whatsapp_language: str = "en"
    second_step_whatsapp_api_url: str = "https://graph.facebook.com/v26.0"
    # Local and CI only: the local senders also append "<number> <code>" lines to this file,
    # so browser tests can type the code. Refused in staging and production.
    second_step_local_code_file: str | None = None
    # The admin sign-in's own OAuth client(s). Providers that give every client the same
    # audience (WorkOS AuthKit: the environment's client id) tell the admin sign-in apart by
    # the token's client_id instead: when this is set, admin tokens must come from one of
    # these clients, product tokens must not, and the admin audience may equal the product's.
    admin_client_ids: tuple[str, ...] = ()
    # Object storage. Endpoint and keys are for MinIO locally; on AWS leave them unset so
    # the bucket is reached through the region endpoint with the task role.
    s3_bucket: str = "mos-local"
    s3_region: str = "ap-south-1"
    s3_endpoint_url: str | None = "http://localhost:9000"
    # The explainer and Academy videos (tools/video, mos.academy): a bucket of their own,
    # written by the Videos workflow. Unset: the Academy shows its lessons without videos.
    guide_videos_bucket: str | None = None
    s3_access_key_id: str | None = "mos"
    s3_secret_access_key: SecretStr | None = SecretStr("mos-local-only")
    upload_max_bytes: int = Field(default=25 * 1024 * 1024, ge=1024)
    upload_url_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    # Malware scanning. "disabled" is for local/CI only and is refused elsewhere.
    av_scanner: Literal["clamd", "disabled"] = "disabled"
    clamd_host: str = "localhost"
    clamd_port: int = 3310
    # Embeddings (provisional client until the P2 model gateway). "local_hashing" is
    # lexical only and refused outside local/CI.
    embedding_provider: Literal["bedrock_cohere", "local_hashing"] = "local_hashing"
    # Amazon Bedrock: embeddings, and the model gateway's backup route (Claude on Bedrock).
    bedrock_region: str = "ap-south-1"
    embedding_model_id: str = "cohere.embed-multilingual-v3"
    # Observability. Logs are JSON outside local unless set. Traces export over OTLP/HTTP
    # when the endpoint is set (e.g. an ADOT collector at http://localhost:4318).
    log_format: Literal["json", "text"] | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    otel_exporter_otlp_endpoint: str | None = None
    otel_sample_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    # Signs single-use execution tokens (Action Gateway to connector worker). Required in
    # staging and production; local and CI fall back to a fixed development key.
    execution_token_secret: SecretStr | None = None
    execution_token_ttl_seconds: int = Field(default=300, ge=30, le=900)
    # A scheduled post found more than this many hours past its time (approved late, or the
    # workers were down) is not sent: it is held for a new time and its planner is told
    # (mos.publishing.engine). Under it, the post still goes out and the delay is recorded.
    publish_late_limit_hours: int = Field(default=6, ge=1, le=168)
    # Credential vault (mos.vault). "aws_kms" in hosted environments, with the vault's own
    # key; "local" wraps data keys with MOS_VAULT_LOCAL_KEY (or a fixed development key)
    # and is refused outside local and CI when a key ring is built.
    vault_provider: Literal["aws_kms", "local"] = "local"
    vault_kms_key_id: str | None = None
    vault_kms_region: str = "ap-south-1"
    vault_local_key: SecretStr | None = None
    # Platform sign-in (OAuth). The redirect URL is the web app's callback page and must be
    # registered with each provider exactly as written here (HTTPS outside local and CI).
    # A provider whose client is not configured cannot be signed in to.
    oauth_redirect_url: str = "http://localhost:3000/integrations/callback"
    oauth_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    # Google Ads sign-in. API access belongs to the Google sign-in client's Cloud project
    # (developer tokens were sunset on 2026-09-09); turn this on once that project has Explorer
    # access or more, since Test access is refused on real ad accounts.
    google_ads_enabled: bool = False
    # Meta (Facebook Login). A Facebook Login for Business configuration, when set, is sent
    # instead of the list of permissions, as Meta recommends for business apps.
    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    meta_login_config_id: str | None = None
    # The token we enter as the Verify Token for the app's webhook in Meta's App Dashboard
    # (Instagram and Page comments and messages). Unset: Meta's set-up GET is refused; its
    # POSTs are checked with ``meta_app_secret`` either way.
    meta_webhook_verify_token: SecretStr | None = None
    # Keys the hash that records whose Google or Meta grant each sign-in is, so a grant is
    # revoked at the provider only when no other sign-in of that person uses it. Unset: no
    # sign-in is ever revoked at the provider (only deleted here). Never rotate it: hashes
    # made under another key would not match, and a shared grant could be revoked.
    sign_in_subject_key: SecretStr | None = None
    # Keys the hashes that find a contact's email address or phone number (backlog 6.5.1)
    # and that the suppression list keeps instead of the address, so an unsubscribed
    # address stays suppressed after its contact is gone. Required in staging and
    # production; local and CI fall back to a fixed development key. Never rotate it:
    # hashes made under another key would not match, and suppressed addresses would be
    # mailed again.
    contact_hash_key: SecretStr | None = None
    # The web app's unsubscribe page; every email links to <url>/<token> and names
    # <url>/<token>/one-click in List-Unsubscribe (RFC 8058). Required (HTTPS) in staging
    # and production, where the connector worker sends email; local and CI use the local
    # web app.
    unsubscribe_url: str | None = None
    # The web app's public pay page for tracked payment links (backlog EP.1); each link's
    # page is <url>/<token>. Required (HTTPS) in staging and production, since the address
    # is printed in QR codes; local and CI use the local web app.
    payment_page_url: str | None = None
    # The web app's address, which links in notices to the team open (the daily approval
    # digest, backlog I.1.3). Required (HTTPS) in staging and production; local and CI use
    # the local web app.
    web_url: str | None = None
    # Where the product's own notices to a customer's team come from (backlog I.1.3): an
    # address at a domain verified in this deployment's Amazon SES, and its region. Unset:
    # nothing is sent in staging and production; local and CI record notices instead.
    notice_email_from: str | None = None
    notice_email_region: str | None = None
    notice_email_name: str = "AutoGrow X"
    notice_email_configuration_set: str | None = None
    # The product's own WhatsApp number for the same notices (backlog I.1.4): the Cloud API
    # phone number id, a system user's token, and the approved utility template's name and
    # language. Unset: no WhatsApp notice is offered or sent in staging and production.
    notice_whatsapp_phone_number_id: str | None = None
    notice_whatsapp_token: SecretStr | None = None
    notice_whatsapp_template: str = "approval_digest"
    notice_whatsapp_language: str = "en"
    # Model gateway (ADR-005, ADR-018). "fake" is deterministic and refused outside local/CI
    # when a gateway is built; "anthropic" needs the Claude API key.
    model_gateway: Literal["anthropic", "fake"] = "fake"
    anthropic_api_key: SecretStr | None = None
    model_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    # AI search visibility (backlog AS.2): the platform's own keys for the assistants it
    # asks. Without a key that assistant is unavailable; a demo check uses the twins.
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    perplexity_api_key: SecretStr | None = None
    # Claude is asked with the Claude API key above (``anthropic_api_key``).
    deepseek_api_key: SecretStr | None = None
    ai_search_claude_model: str = "claude-opus-5-5"
    # Map Grid (backlog "Map Grid"): the platform's Google Maps Platform key with Places API
    # (New) on. Without it only demo checks run.
    google_places_api_key: SecretStr | None = None
    ai_search_deepseek_model: str = "deepseek-flash"
    ai_search_openai_model: str = "gpt-6.3-astra"
    ai_search_gemini_model: str = Field(default="gemini-3.8-flash", pattern=r"^[a-z0-9.\-]+$")
    ai_search_perplexity_effort: Literal["fast", "low", "medium", "high", "xhigh"] = "fast"
    # SDK retries per route before the gateway moves to the next route.
    model_max_retries: int = Field(default=1, ge=0, le=5)
    # Model spend limits per organization in US cents, used until an owner sets its own
    # (backlog 2.1.3; placeholders until plan pricing, OD-03). Same values as
    # mos.model_gateway.quota.QuotaDefaults.
    model_daily_quota_minor: int = Field(default=2_500, ge=0)
    model_monthly_quota_minor: int = Field(default=50_000, ge=0)
    # Store each model attempt's request and answer, redacted (model_transcript).
    model_transcripts: bool = True
    # Image and video generation (backlog 4.2.4). OD-16 (2026-12-18): Stability AI images
    # and Luma Ray2 video on Amazon Bedrock ("bedrock"), in media_bedrock_region, the only
    # region those models are offered in. Unset means the deterministic fake in local and
    # CI runs and no provider in staging and production; the fake is refused there.
    media_provider: Literal["none", "fake", "bedrock"] | None = None
    media_bedrock_region: str = "us-west-2"
    # Recording the explainer videos only (tools/video): the fake provider returns the
    # picture in this folder whose name, as a slug, is in the prompt's slug, instead of
    # coloured blocks. Unused by staging and production, which refuse the fake provider.
    media_fake_samples: str | None = None
    # Where Luma Ray2 writes its videos (s3://bucket/prefix, a bucket in
    # media_bedrock_region); each video is copied into the asset store and deleted here.
    # Without it Bedrock makes images only.
    media_video_output_uri: str | None = Field(
        default=None, pattern=r"^s3://[a-z0-9.-]{3,63}(/.*)?$"
    )
    # Google's Gemini image models (Nano Banana Pro, then Nano Banana 2) through the Gemini
    # API, routed before Stability when the chosen provider is Bedrock (owner, 2026-12-20:
    # "use top-end models"). The key must be on a project with billing on (paid tier).
    media_gemini_api_key: SecretStr | None = None
    # Voice-overs for the video maker (ADR-037): Amazon Polly's generative voices in this
    # region when the chosen provider is Bedrock (ap-southeast-1 is the closest region that
    # has them). The task role needs polly:SynthesizeSpeech; None turns voice-overs off.
    media_speech_region: str | None = "ap-southeast-1"
    # Clip Mine (2026-12-28): Amazon Transcribe hears a long video's words, in s3_region (the
    # asset bucket's own region), when the chosen provider is Bedrock. The task role needs
    # transcribe:StartTranscriptionJob, GetTranscriptionJob and DeleteTranscriptionJob.
    media_transcribe: bool = True
    # Free stock libraries (backlog 4.3.4): the platform's own keys, never a tenant's. A
    # library without its key is off. Openverse and Wikimedia Commons need no key.
    # Freesound's API terms allow free use only for non-commercial purposes: set its key
    # only once Freesound has agreed to commercial use. stock_contact goes in the
    # User-Agent Wikimedia asks for (a page or address that reaches the operator).
    stock_pexels_key: SecretStr | None = None
    stock_unsplash_key: SecretStr | None = None
    stock_unsplash_app: str = Field(default="autogrowx", pattern=r"^[a-z0-9_-]{1,50}$")
    stock_pixabay_key: SecretStr | None = None
    stock_coverr_key: SecretStr | None = None
    stock_freesound_key: SecretStr | None = None
    stock_openverse: bool = True
    stock_openverse_token: SecretStr | None = None
    stock_wikimedia: bool = True
    stock_contact: str = Field(default="https://marketing.aertrip.com", max_length=200)
    # Local and CI only: answer every stock library from mos.creative.stock_twin instead.
    stock_twin: bool = False
    # Simulated (practice) platforms keep their state in Redis, so the API and every worker
    # read the same practice account (mos.connectors.simulated.shared). Tests that run
    # everything in one process turn it off.
    simulated_shared_state: bool = True
    # Kling 3.0 video through the Higgsfield API ("<key id>:<key secret>"), routed before
    # Luma Ray2 when the chosen provider is Bedrock (owner, 2026-12-20).
    media_higgsfield_api_key: SecretStr | None = None
    # "Starring You" (ADR-045): a person's own cloned voice through ElevenLabs Instant Voice
    # Cloning. The key's plan must be Starter or higher: the free plan has no voice cloning
    # and no commercial licence (elevenlabs.io/pricing, read 2026-12-28). None turns own
    # voices off. Talking clips use the Higgsfield key above (Speak v2).
    media_elevenlabs_api_key: SecretStr | None = None
    # Web page capture for research (backlog 3.1.3) refuses private addresses. Local and CI
    # runs serve their test pages on this machine, so they may turn the check off; refused
    # in staging and production.
    research_fetch_allow_private: bool = False
    # Temporal (ADR-003, OD-09): a local dev server by default; Temporal Cloud in hosted
    # environments, reached with TLS and an API key.
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_api_key: SecretStr | None = None
    # None means TLS exactly when an API key is set.
    temporal_tls: bool | None = None
    # Task queues are "<prefix>-<pool>", so environments sharing a namespace stay apart.
    temporal_task_queue_prefix: str = Field(default="mos", pattern=r"^[a-z][a-z0-9-]{0,30}$")

    @property
    def execution_token_key(self) -> bytes:
        if self.execution_token_secret is not None:
            return self.execution_token_secret.get_secret_value().encode()
        if self.environment in {"staging", "production"}:
            raise ValueError("MOS_EXECUTION_TOKEN_SECRET is required")
        return b"local-and-ci-only-execution-token-key"

    @property
    def contact_hash_secret(self) -> bytes:
        hosted = self.environment in {"staging", "production"}
        if self.contact_hash_key is not None:
            key = self.contact_hash_key.get_secret_value()
            if hosted and len(key) < 32:
                raise ValueError("MOS_CONTACT_HASH_KEY must hold 32+ characters")
            return key.encode()
        if hosted:
            raise ValueError("MOS_CONTACT_HASH_KEY is required")
        return b"local-and-ci-only-contact-hash-key"

    @property
    def web_base(self) -> str:
        hosted = self.environment in {"staging", "production"}
        if self.web_url is None:
            if hosted:
                raise ValueError("MOS_WEB_URL is required")
            return "http://localhost:3000"
        if hosted and not self.web_url.startswith("https://"):
            raise ValueError("MOS_WEB_URL must be an HTTPS address")
        return self.web_url.rstrip("/")

    @property
    def notice_sender(self) -> tuple[str, str, str, str | None] | None:
        """Region, address, name and configuration set of the notice sender, when set."""
        if self.notice_email_from is None:
            return None
        address = self.notice_email_from.strip()
        if address.count("@") != 1 or any(c.isspace() for c in address):
            raise ValueError("MOS_NOTICE_EMAIL_FROM must be one email address")
        if not self.notice_email_region:
            raise ValueError("MOS_NOTICE_EMAIL_REGION is required with MOS_NOTICE_EMAIL_FROM")
        return (
            self.notice_email_region,
            address,
            self.notice_email_name,
            self.notice_email_configuration_set,
        )

    @property
    def notice_whatsapp(self) -> tuple[str, str, str, str] | None:
        """Phone number id, token, template and language of the WhatsApp notice sender."""
        number, token = self.notice_whatsapp_phone_number_id, self.notice_whatsapp_token
        if number is None and token is None:
            return None
        if not number or not number.isdigit() or token is None or not token.get_secret_value():
            raise ValueError(
                "MOS_NOTICE_WHATSAPP_PHONE_NUMBER_ID (digits) and MOS_NOTICE_WHATSAPP_TOKEN "
                "are set together"
            )
        return (
            number,
            token.get_secret_value(),
            self.notice_whatsapp_template,
            self.notice_whatsapp_language,
        )

    @property
    def unsubscribe_base(self) -> str:
        hosted = self.environment in {"staging", "production"}
        if self.unsubscribe_url is None:
            if hosted:
                raise ValueError("MOS_UNSUBSCRIBE_URL is required")
            return "http://localhost:3000/unsubscribe"
        if hosted and not self.unsubscribe_url.startswith("https://"):
            raise ValueError("MOS_UNSUBSCRIBE_URL must be an HTTPS address")
        return self.unsubscribe_url.rstrip("/")

    @property
    def unsubscribe_token_key(self) -> bytes:
        """Signs unsubscribe links: a key of its own, derived from the contact hash key, which
        is never rotated, so links in old email keep working."""
        return hmac.new(self.contact_hash_secret, b"mos-unsubscribe-links", "sha256").digest()

    @property
    def second_step_code_key(self) -> bytes:
        """Keys the hashes of sign-in codes: derived from the contact hash key."""
        return hmac.new(self.contact_hash_secret, b"mos-second-step-codes", "sha256").digest()

    @property
    def payment_page_base(self) -> str:
        hosted = self.environment in {"staging", "production"}
        if self.payment_page_url is None:
            if hosted:
                raise ValueError("MOS_PAYMENT_PAGE_URL is required")
            return "http://localhost:3000/pay"
        if hosted and not self.payment_page_url.startswith("https://"):
            raise ValueError("MOS_PAYMENT_PAGE_URL must be an HTTPS address")
        return self.payment_page_url.rstrip("/")

    @property
    def short_link_base(self) -> str:
        """Where short addresses live: ``/l`` at the root of the site that serves the pay
        pages (``<site>/l/<code>``)."""
        parts = urlsplit(self.payment_page_base)
        return f"{parts.scheme}://{parts.netloc}/l"

    @property
    def payment_link_token_key(self) -> bytes:
        """Signs the tokens in payment link page addresses: a key of its own, derived from
        the contact hash key, which is never rotated, so printed QR codes keep working."""
        return hmac.new(self.contact_hash_secret, b"mos-payment-links", "sha256").digest()

    @property
    def resolved_log_format(self) -> str:
        if self.log_format is not None:
            return self.log_format
        return "text" if self.environment == "local" else "json"

    @model_validator(mode="before")
    @classmethod
    def _hosted_storage_uses_task_role(cls, data: Any) -> Any:
        """The S3 defaults above point at local MinIO. On AWS the bucket is reached through
        the regional endpoint with the task role, so unset values mean "none" there."""
        if isinstance(data, dict) and data.get("environment") in {"staging", "production"}:
            for key in ("s3_endpoint_url", "s3_access_key_id", "s3_secret_access_key"):
                data.setdefault(key, None)
        return data

    @model_validator(mode="after")
    def _hosted_environments_scan_uploads(self) -> "Settings":
        if self.environment in {"staging", "production"}:
            if self.av_scanner != "clamd":
                raise ValueError("uploads must be malware-scanned in staging and production")
            if self.embedding_provider == "local_hashing":
                raise ValueError("the local hashing embedder is for local and CI only")
            secret = self.execution_token_secret
            if secret is None or len(secret.get_secret_value()) < 32:
                raise ValueError("MOS_EXECUTION_TOKEN_SECRET must hold 32+ characters")
        return self

    @model_validator(mode="after")
    def _research_fetches_public_pages_only(self) -> "Settings":
        if self.stock_twin and self.environment in {"staging", "production"}:
            raise ValueError("MOS_STOCK_TWIN is for local and CI only")
        if self.research_fetch_allow_private and self.environment in {"staging", "production"}:
            raise ValueError("MOS_RESEARCH_FETCH_ALLOW_PRIVATE is for local and CI only")
        return self

    @model_validator(mode="after")
    def _session_tokens_have_what_they_need(self) -> "Settings":
        if self.auth_session_client_id is not None:
            if self.workos_api_key is None:
                raise ValueError("MOS_WORKOS_API_KEY is required with MOS_AUTH_SESSION_CLIENT_ID")
            if not self.auth_session_client_id.startswith("client_"):
                raise ValueError(
                    "MOS_AUTH_SESSION_CLIENT_ID must be a WorkOS client id (client_...)"
                )
            hosted = self.environment in {"staging", "production"}
            if hosted and not self.workos_api_url.startswith("https://"):
                raise ValueError("MOS_WORKOS_API_URL must use https outside local and CI")
        if self.second_step == "own" and self.auth_session_client_id is None:
            # The own second step happens on the own sign-in screens; the hosted page has none.
            raise ValueError(
                "MOS_SECOND_STEP=own needs the own sign-in screens (MOS_AUTH_SESSION_CLIENT_ID)"
            )
        return self

    @model_validator(mode="after")
    def _company_sign_in_provider_is_real(self) -> "Settings":
        if self.company_sign_in_provider == "local" and self.environment in {
            "staging",
            "production",
        }:
            raise ValueError("MOS_COMPANY_SIGN_IN_PROVIDER=local is for local and CI only")
        if self.company_sign_in_provider == "workos" and self.workos_api_key is None:
            raise ValueError(
                "MOS_WORKOS_API_KEY is required with MOS_COMPANY_SIGN_IN_PROVIDER=workos"
            )
        return self

    @model_validator(mode="after")
    def _two_step_provider_is_real(self) -> "Settings":
        if self.two_step_provider == "local" and self.environment in {"staging", "production"}:
            raise ValueError("MOS_TWO_STEP_PROVIDER=local is for local and CI only")
        if self.two_step_provider == "workos" and self.workos_api_key is None:
            raise ValueError("MOS_WORKOS_API_KEY is required with MOS_TWO_STEP_PROVIDER=workos")
        hosted = self.environment in {"staging", "production"}
        if hosted and "local" in {self.second_step_sms, self.second_step_whatsapp}:
            raise ValueError("local sign-in code senders are for local and CI only")
        if hosted and self.second_step_local_code_file:
            raise ValueError("MOS_SECOND_STEP_LOCAL_CODE_FILE is for local and CI only")
        if self.second_step_sms == "aws":
            if not self.second_step_sms_origination:
                raise ValueError("MOS_SECOND_STEP_SMS_ORIGINATION is required for text codes")
            if "{code}" not in self.second_step_sms_text:
                raise ValueError("MOS_SECOND_STEP_SMS_TEXT must contain {code}")
        if self.second_step_whatsapp == "meta" and (
            not self.second_step_whatsapp_phone_number_id or self.second_step_whatsapp_token is None
        ):
            raise ValueError("WhatsApp codes need a phone number id and an access token")
        return self

    @model_validator(mode="after")
    def _admin_audience_is_separate(self) -> "Settings":
        # The same audience would let product tokens reach the platform admin API, unless the
        # admin sign-in is told apart by its own client (admin_client_ids).
        if self.admin_audience == self.auth_audience and not self.admin_client_ids:
            raise ValueError(
                "MOS_ADMIN_AUDIENCE must differ from MOS_AUTH_AUDIENCE "
                "unless MOS_ADMIN_CLIENT_IDS is set"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
