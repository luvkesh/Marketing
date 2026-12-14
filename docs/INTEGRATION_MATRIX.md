# Integration Matrix

Status: Phase 0 draft v0.1. **Every row below must be re-validated against the platform's official documentation when the connector is designed** (PRD §20.2). Statements marked "verify" are from public documentation and reporting as of Dec 2026 and change often. Nothing here asserts an endpoint exists; endpoint design happens in the connector's own spec.

## 1. Integration waves (proposed, see OD-05)
| Wave | Phase | Platforms |
|---|---|---|
| A: measurement first | P2 | GA4, Google Search Console, Meta (FB/IG insights read), CSV/manual upload, simulated connectors |
| B: organic | P5 | India-first order (OD-05): Instagram, YouTube, Facebook Pages, LinkedIn Pages, X; WhatsApp Business (OD-15, approved); assisted mode for Threads, Pinterest, Snapchat, Reddit until approved; TikTok only for non-India markets |
| C: owned | P6 | WordPress, Shopify, Webflow; email ESP (OD-12) |
| D: paid + commercial | P7 | Meta Ads, Google Ads (incl. YouTube), LinkedIn Ads, TikTok Ads; CRM (HubSpot/Salesforce); orders (Shopify/first-party) |

## 2. Connector interface
```python
class Connector(Protocol):
    platform: str
    capability_profile_version: str
    simulated: bool
    async def authenticate(self, org, redirect) -> AuthStart
    async def complete_auth(self, code) -> CredentialRef          # stored in vault
    async def verify_connection(self, account) -> HealthResult
    async def discover_capabilities(self, account) -> CapabilityProfile
    async def sync(self, account, resource, window) -> SyncResult  # raw payload persisted
    async def execute(self, account, action: ApprovedAction) -> ExecutionResult  # only via Action Gateway token
    async def verify_execution(self, account, result) -> Verification
    async def handle_webhook(self, headers, body) -> list[DomainEvent]  # signature verified first
    async def reconcile(self, account, window) -> ReconcileReport
    async def refresh_token(self, credential) -> CredentialRef
```
Rate limiting: per-platform token buckets in Redis keyed by app + account; backoff honours platform headers.

**As built (P2, backlog 2.5.1):** `mos/connectors/sdk.py` defines the v1 subset: `profile` (capability profile with channel, sync resources, metric keys from the KPI registry, executable action types from the gateway catalogue, unavailable markets, official docs and the date read, rate limit, the freshness SLA its accounts' sources take, default 36 hours, and `settlement_days`, the days the platform may still change after a day ends, default 0), `verify_connection`, `sync` (returns the raw payload plus observation drafts parsed from it), `execute` (takes an `ApprovedAction`) and `verify_execution`. Errors: `RateLimitedError` (with retry-after), `TransientError`, `AuthExpiredError`, `PermanentError`. `Account` never carries credentials. Webhooks and reconciliation join the contract with the first platform connector that needs them. Sign-in (P2, 2.5.3): a profile names its `oauth_provider` and the `oauth_scopes` it needs, and a `SignInConnector` lists the accounts a sign-in reaches (`accounts(access_token)`); `mos/connectors/oauth.py` holds the providers (Google, and Meta from P2 2.6.5: Facebook Login manual flow without PKCE, long-lived token exchange, granted permissions from `/me/permissions`, optional Facebook Login for Business `config_id`, and `appsecret_proof` on every Graph call through a prover the connector gets in place of the app secret; endpoints from their docs with the date read) and the authorization-code flow with PKCE (S256), code exchange, refresh and revoke over HTTP. `mos/connectors/ratelimit.py` implements the shared token buckets (Redis time, atomic Lua, Retry-After blocks that only extend). Every connector must pass the conformance kit in `apps/api/tests/connector_conformance.py`. The first connector is `simulated_social` (demo realm only).

**Accounts and execution (P2):** `integration_account` (module `mos.integrations`) links a brand to a platform account without holding credentials. Connect and revoke are always-human gateway actions: the decision, the redeemed execution token and the outcome are stored, and a refusal (for example under a pause) is kept and reported. Connecting creates the measurement source the account's syncs fill (`data_source.connector`), which refuses manual uploads. The gateway's integration port reads these accounts (`connected`, `scope_missing` when the connector cannot do the action, `token_expired`, `not_connected`). `mos/integrations/worker.py::execute_allowed` is the only caller of `Connector.execute`: it checks the account and rate limit before redeeming the token, then records every outcome; an error after sending is stored as `unknown` for reconciliation and the token is spent. Real platforms connect from a sign-in (`mos/integrations/sign_in.py`): the person who starts it is sent to the provider with a single-use state (only its hash is kept) and a PKCE challenge; on return the code is exchanged, every requested scope must be granted, the accounts the sign-in reaches are listed and the tokens are sealed in the vault (ADR-021); the person then connects listed accounts, each an `integration.connect` gateway decision, and the accounts share the one sealed sign-in. In the web app (P2, 2.5.3 web): "Sign in with Google" on the integrations page starts the sign-in and sends the person to the provider, with a sealed, httpOnly, SameSite=Lax cookie scoped to `/integrations/callback` naming the brand and sign-in; the callback forwards the provider's answer (code or error, and the state) to the API once, deletes the cookie and opens the sign-in's page, which lists the accounts to connect or explains why it ended. An expired or disconnected sign-in account offers "Sign in again"; the account-ID form is offered only for platforms without a sign-in. A sign-in nothing was connected from is deleted from the vault when it expires; connecting an account with a newer sign-in replaces its old one. Such accounts sync only in the connector worker (`connectors` pool): `mos/integrations/credentials.py` opens the sealed sign-in, refreshes the access token five minutes before it ends (sealing the new one in its place; `invalid_grant` marks the account expired) and passes only the access token to the connector in `Account.access_token` for that call. The API process seals and never opens, so `POST …/sync` answers 409 `sync_in_worker` for these platforms.

**Sync into measurement (P2, backlog 2.6.1 for connectors):** `integrations.sync` takes a connected account, a resource and a window (each connector caps its length), asks the shared rate limiter first, then calls `Connector.sync`. `measurement.ingest_connector_sync` is the only writer: the raw payload is stored write-once with its SHA-256, the sync run is idempotent on resource, window and payload hash, every draft is validated against the KPI registry and the window, unchanged values are skipped and changed values supersede the earlier observation (so re-syncing an overlapping window never double counts). Platform errors map to: rate limited → the account is blocked in Redis and the API answers 429; auth expired → the account becomes `expired` (the gateway then reports `token_expired`) and the API answers 409; transient → 503; permanent → 422. Simulated accounts sync into the demo realm only, so their numbers never reach live calculations. Scheduled syncs (P2, 2.6.7): the `AccountSync` workflow syncs each connected account every `sync_interval_hours` of its connector (6 by default) and raises stale alerts (ORCHESTRATION_DESIGN.md §2); connecting, revoking and an expiry emit `integration.connected` / `integration.revoked` / `integration.expired` outbox events, which the relay turns into starts and signals.

## 3. Platform matrix
Legend: ✅ supported via official API (verify) · 🟡 supported with app review / partner approval / restrictions · 🔶 assisted/export only until approval · ❌ not planned.

| Platform | Organic publish | Read analytics | Comments/inbox | Ads | Key constraints to resolve |
|---|---|---|---|---|---|
| Instagram (Graph API, Business/Creator accounts) | 🟡 images, carousels, reels, stories | 🟡 insights read **built (P2, 2.6.5)**: `mos/connectors/instagram` (README lists the docs read 2026-12-13); Meta sign-in with `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement`; daily account reach only (Meta documents engagement only as range totals, so it waits for a check against a real account); not yet run against a real account | 🟡 comments | via Meta Ads | Meta app review + business verification; rolling 24h API publishing cap per account (query `content_publishing_limit`); media must be at a public URL. [docs](https://developers.facebook.com/docs/instagram-platform/content-publishing/) |
| Facebook Pages | 🟡 | 🟡 insights read **built (P2, 2.6.5)**: `mos/connectors/facebook_pages` (README lists the docs read 2026-12-13, Graph API v26.0); Meta sign-in with `pages_show_list`, `pages_read_engagement`, `read_insights`; daily views, viewers and post engagements; not yet run against a real Page | 🟡 | Meta Marketing API 🟡 | App review, Page permissions, Business Manager; Meta issues no refresh token, so a person signs in again about every 60 days |
| Meta Ads | — | 🟡 | — | 🟡 create/edit/pause | Ads Management Standard Access needed for scale; spend caps also set on platform as second guard |
| YouTube Data API | 🟡 upload | ✅ Analytics API | 🟡 | via Google Ads | Default daily quota units; uploads from unverified API projects may be locked private until audit (verify) |
| X | 🟡 | 🟡 | 🟡 | X Ads (separate access) | Pricing moved to pay-per-use in 2026; costs per post/read must enter COST_MODEL. [pricing](https://docs.x.com/x-api/getting-started/pricing) |
| LinkedIn Pages | 🟡 | 🟡 | 🟡 | LinkedIn Marketing API 🟡 | Community Management API requires app review (development tier → standard tier). [overview](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-overview) |
| Threads | 🟡 | 🟡 | 🟡 | — | Separate Threads API; verify current scopes |
| TikTok | 🔶 → 🟡 | 🟡 | limited | TikTok Marketing API 🟡 | Content Posting API: unaudited clients can only post private content; audit required for public direct post. [guidelines](https://developers.tiktok.com/doc/content-sharing-guidelines) |
| Pinterest | 🟡 | 🟡 | — | 🟡 | Trial vs standard access |
| Snapchat | 🔶 | 🔶 | — | Snap Marketing API 🟡 | Organic public API access limited; assisted mode |
| Reddit | 🔶 | 🔶 | 🔶 | Reddit Ads 🟡 | Community rules + API terms; default assisted, human-posted |
| WhatsApp Business Platform (Cloud API) | 🟡 template broadcasts to opted-in contacts; free-form replies only inside the customer service window | 🟡 delivery/read status via webhooks | 🟡 two-way inbox | Click-to-WhatsApp via Meta Ads | Meta business verification + display-name approval; message templates need Meta approval; per-message charges by category (marketing/utility/authentication) and country must enter COST_MODEL; messaging tier limits; quality rating can throttle sending; opt-in must be recorded. Verify current pricing model and window rules at connector design. |
| Google Ads | — | ✅ | — | 🟡 | Developer token (test → basic → standard access) |
| GA4 | — | ✅ Data API. **Built (P2, 2.6.5)**: `mos/connectors/ga4` (README lists the docs read 2026-12-13); Google sign-in with `analytics.readonly`; daily sessions, engaged sessions and Organic Search sessions; not yet run against a real property | — | — | Quotas per property; sampled reports are stored as missing, thresholded gaps as withheld, "(other)" rollups make organic missing; data can change for 24–48 hours (settles after 3 days) |
| Search Console | — | ✅ **Built (P2, 2.6.5)**: `mos/connectors/search_console` (README lists the docs read 2026-12-13); Google sign-in with `webmasters.readonly`; daily clicks, impressions and impression-weighted position, final data only; per-query rows (P3, 3.1.6: top 1,000 queries a day, one call per day); not yet run against a real property | — | — | Data delay ~2–3 days (final data only; the last five days are re-read); row limits; branded/non-brand split needs branded-query rules |
| WordPress | ✅ REST (app passwords / OAuth plugin) | — | — | — | Staging depends on host; plugin may be required |
| Shopify | ✅ Admin API | ✅ orders | — | — | Protected zones: checkout, payments, policies |
| Webflow | ✅ Data API | — | — | — | Publish is site-level; staging via draft items |
| CRM (HubSpot, Salesforce) | — | ✅ | — | — | Field mapping per org; PII minimization |
| Email ESP (TBD) | ✅ send | ✅ | — | — | Consent + unsubscribe; sender domain auth |
| AI providers | — | — | — | — | via model gateway: Claude API first, Claude on Amazon Bedrock (ap-south-1, global profile) as the backup (OD-08, decided 2026-12-14); per-provider data-retention terms per tenant |

## 4. Market availability
TikTok, X and others vary by country (e.g. TikTok is unavailable in India). Capability profiles carry `market_availability`, checked when a brand's markets are set. **Aertrip-relevant**: if India is a launch market, TikTok is excluded there (verify current status).

## 5. Assisted publishing mode
When a capability is 🔶: system prepares final assets + copy + schedule, sends a task to a human (mobile push/email/in-app) with one-tap copy and download; human pastes the resulting post URL; reconciliation job verifies the URL resolves and stores the external id. Never browser automation or scraping against platform terms.

## 6. Simulation policy
`connectors/simulated/<platform>` implement the same interface with deterministic fixtures. Data written by them is `data_realm='demo'`. UI shows a persistent "Simulated" badge on any account, post, or metric from a simulated connector.

## 7. Per-connector checklist (definition of ready)
Official doc links + date read · auth flow & scopes · app review requirements & lead time · rate limits/quotas · webhook signature method · idempotency support · verification method for publish/spend · data delay/settlement window · sandbox availability · ToS restrictions on automation/AI content labelling.
