"""Integrations: available connectors, a brand's connected accounts, and connecting a
platform with a person's sign-in (backlog 2.5.x)."""

import importlib
from datetime import UTC, date, datetime
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.ads import campaigns as ad_campaigns
from mos.ads import leads as ad_leads
from mos.api.deps import BrandScope, Maker, Store, brand_scope, require
from mos.community import sales_assistant as whatsapp_inbox
from mos.community import service as community
from mos.connectors import registry as connectors
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import Ads, SyncWindow, deployment_ready
from mos.connectors.search_console import PAGES as SEARCH_PAGES
from mos.connectors.search_console import QUERIES as SEARCH_QUERIES
from mos.connectors.search_console import QUERY_PAGES as SEARCH_QUERY_PAGES
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.email import events as email_events
from mos.integrations import service, token_sign_in
from mos.integrations import sign_in as sign_ins
from mos.integrations.models import IntegrationSignIn
from mos.integrations.service import Outcome, TokenConfig
from mos.integrations.sign_in import SignInDeps
from mos.measurement.ads import campaign_kpis
from mos.reputation import service as reputation
from mos.research import query_pages, refreshes, trends
from mos.whatsapp import costs as whatsapp_costs
from mos.whatsapp import statuses as whatsapp_statuses
from mos.whatsapp import templates as whatsapp_templates

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["integrations"])
OrgRead = Annotated[OrgContext, Depends(require("org.read"))]
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("integrations.manage"))]
SyncData = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]


def get_tokens(request: Request) -> TokenConfig:
    settings: Settings = request.app.state.settings
    return TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)


Tokens = Annotated[TokenConfig, Depends(get_tokens)]


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


Limiter = Annotated[RateLimiter, Depends(get_limiter)]


def get_sign_in_deps(request: Request) -> SignInDeps:
    state = request.app.state
    return SignInDeps(state.oauth_http, state.sealer, state.oauth_apps, state.sign_in_subject_key)


SignIns = Annotated[SignInDeps, Depends(get_sign_in_deps)]


class ConnectorAdsOut(BaseModel):
    """How the platform runs paid campaigns, so a form offers only what it takes."""

    name: str
    day_most: list[int] = Field(
        default_factory=lambda: [1, 1],
        description="The most one day may spend, as a fraction [numerator, denominator] of "
        "a daily budget (Meta 5/4, Google 2/1).",
    )
    learning_days: int = Field(
        default=7, description="Days after a launch when only a pause or a resume changes it."
    )
    objectives: list[str] = Field(
        description="The platform's objectives (campaign types); the first is the default."
    )
    ad_objectives: list[str] = Field(
        description="Objectives whose campaigns carry an ad made here from approved creative."
    )
    ad_group_objectives: list[str] = Field(
        description="Objectives whose campaigns carry an ad group (Meta: ad set) made here."
    )
    chat_objectives: list[str] = Field(
        description="Objectives whose ads made here open a chat with the brand's WhatsApp "
        "number (Meta: click-to-WhatsApp ads); empty when not offered."
    )
    form_objectives: list[str] = Field(
        description="Objectives whose ads made here carry a form (Meta: lead ads); empty "
        "when not offered."
    )
    budget_kinds: list[str]
    audience_fields: list[str]
    age_steps: list[int] | None = Field(
        description="Ages it targets in ranges starting on these (None: any whole year)."
    )
    kpis: list[str] = Field(
        description="Registry KPIs a campaign's own numbers give, so it can be judged on them."
    )


class TokenFieldOut(BaseModel):
    key: str
    label: str
    help: str = Field(description="Where to find it on the platform, in plain words.")
    secret: bool = Field(description="Sealed and never shown again (a token).")
    pattern: str | None = Field(description="A pattern the value must match (Python re).")


class TokenSignInOut(BaseModel):
    """What a person pastes to connect it, and the platform's page on making the token."""

    fields: list[TokenFieldOut]
    how_to: str


class ConnectorOut(BaseModel):
    platform: str
    version: str
    channel: str
    simulated: bool
    sync_resources: list[str]
    metrics: list[str]
    actions: list[str]
    unavailable_markets: list[str]
    sign_in: str | None = Field(
        description=(
            "The provider a person signs in with to connect it (None: simulated, or reached "
            "with the deployment's own cloud role)."
        )
    )
    connectable: bool = Field(
        description=(
            "True when it can be connected here: simulated, reached with the deployment's "
            "own cloud role, or its sign-in is set up."
        )
    )
    web_vitals: bool = Field(
        False, description="It reads a site's Core Web Vitals (connected from the site)."
    )
    page_numbers: bool = Field(
        False, description="It reads numbers for single pages: the account's tracked pages."
    )
    ads: ConnectorAdsOut | None = Field(None, description="Set when it runs paid campaigns.")
    token_sign_in: TokenSignInOut | None = Field(
        None, description="Set when it connects with a pasted token instead of a sign-in."
    )


def _ads_out(rules: Ads | None) -> ConnectorAdsOut | None:
    if rules is None:
        return None
    return ConnectorAdsOut(
        name=rules.name,
        objectives=list(rules.objectives),
        ad_objectives=sorted(rules.ad_objectives),
        ad_group_objectives=sorted(rules.ad_group_objectives),
        chat_objectives=sorted(rules.chat_objectives),
        form_objectives=sorted(rules.form_objectives),
        budget_kinds=list(rules.budget_kinds),
        audience_fields=sorted(rules.audience_fields),
        age_steps=list(rules.age_steps) if rules.age_steps is not None else None,
        kpis=campaign_kpis(),
        day_most=list(rules.day_most),
        learning_days=rules.learning_days,
    )


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(ctx: OrgRead, deps: SignIns) -> list[ConnectorOut]:
    return [
        ConnectorOut(
            platform=p.platform,
            version=p.version,
            channel=p.channel,
            simulated=p.simulated,
            sync_resources=list(p.sync_resources),
            metrics=list(p.metrics),
            actions=list(p.actions),
            unavailable_markets=list(p.unavailable_markets),
            sign_in=p.oauth_provider,
            connectable=(
                p.simulated
                or p.deployment_access
                or p.token_sign_in is not None
                or p.oauth_provider in deps.apps
            )
            and deployment_ready(c),
            web_vitals=p.web_vitals is not None,
            page_numbers=p.page_numbers is not None,
            ads=_ads_out(p.ads),
            token_sign_in=None
            if p.token_sign_in is None
            else TokenSignInOut(
                fields=[
                    TokenFieldOut(
                        key=f.key, label=f.label, help=f.help, secret=f.secret, pattern=f.pattern
                    )
                    for f in p.token_sign_in.fields
                ],
                how_to=p.token_sign_in.how_to,
            ),
        )
        for c in connectors.connectors().values()
        for p in (c.profile,)
    ]


class ConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str = Field(min_length=1, max_length=40)
    account_ref: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._:@-]+$")
    display_name: str = Field(min_length=1, max_length=200)
    idempotency_key: IdemKey | None = None


class RevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: IdemKey | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    platform: str
    channel: str
    account_ref: str
    display_name: str
    data_realm: str
    status: str
    data_source_id: UUID | None
    connected_by: UUID
    connected_at: datetime
    connect_action_id: UUID
    revoked_by: UUID | None
    revoked_at: datetime | None
    revoke_action_id: UUID | None
    last_error: str | None
    tracked_urls: list[str] = Field(
        description="Pages it reads beside its own numbers (Core Web Vitals, page numbers)."
    )


def _result(outcome: Outcome) -> Any:
    # Raised only after the session committed, so the gateway decision is kept.
    if outcome.problem is not None:
        raise outcome.problem
    return outcome.account


@router.get("/brands/{brand_id}/integrations", response_model=list[AccountOut])
async def list_integrations(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await service.list_accounts(session, s.brand_id)


@router.post(
    "/brands/{brand_id}/integrations",
    response_model=AccountOut,
    status_code=201,
    responses={200: {"model": AccountOut, "description": "The account was already connected."}},
)
async def connect(
    body: ConnectIn, response: Response, s: Manage, maker: Maker, store: Store, tokens: Tokens
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        outcome = await service.connect(
            session,
            s.ctx,
            store,
            tokens,
            s.brand_id,
            platform=body.platform,
            account_ref=body.account_ref,
            display_name=body.display_name,
            idempotency_key=body.idempotency_key,
        )
    if outcome.problem is None and not outcome.created:
        response.status_code = 200
    return _result(outcome)


class TokenConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str = Field(min_length=1, max_length=40)
    fields: dict[str, str] = Field(
        max_length=10,
        description="The connector's token_sign_in fields by key. Secrets are sealed and "
        "never returned.",
    )
    idempotency_key: IdemKey | None = None


@router.post(
    "/brands/{brand_id}/integrations/tokens",
    response_model=AccountOut,
    status_code=201,
    responses={200: {"model": AccountOut, "description": "Already connected with this token."}},
)
async def connect_with_token(
    body: TokenConnectIn,
    response: Response,
    s: Manage,
    maker: Maker,
    store: Store,
    tokens: Tokens,
    deps: SignIns,
) -> Any:
    """Connect an account with a token the person pasted (a Mastodon access token, a
    Discord webhook link): checked with the platform, sealed, then connected through the
    Action Gateway."""
    async with tenant_session(s.ctx, maker) as session:
        done = await token_sign_in.connect(
            session,
            s.ctx,
            store,
            tokens,
            deps.sealer,
            s.brand_id,
            platform=body.platform,
            fields=body.fields,
            idempotency_key=body.idempotency_key,
            now=datetime.now(UTC),
        )
    if done.outcome.problem is None and not done.outcome.created:
        response.status_code = 200
    return _result(done.outcome)


@router.post("/brands/{brand_id}/integrations/{account_id}/revoke", response_model=AccountOut)
async def revoke(
    account_id: UUID, body: RevokeIn, s: Manage, maker: Maker, store: Store, tokens: Tokens
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get_account(session, s.brand_id, account_id)
        # An ad account is not let go while a campaign on it may spend (409
        # ``campaigns_running``): nothing here could pause it afterwards.
        if row.status != "revoked":
            await ad_campaigns.keeps_account(session, row)
        outcome = await service.revoke(
            session, s.ctx, store, tokens, row, idempotency_key=body.idempotency_key
        )
    return _result(outcome)


class SyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource: str = Field(min_length=1, max_length=60)
    window_start: date
    window_end: date


class SyncOut(BaseModel):
    sync_run_id: UUID
    data_source_id: UUID
    window_start: date
    window_end: date
    raw_sha256: str | None
    created: bool = Field(description="False when this exact payload was already stored.")
    written: int = Field(description="New or changed observations stored by this run.")
    unchanged: int = Field(description="Numbers the platform reported again unchanged.")
    comments_new: int = Field(0, description="Comments read for the first time (post_comments).")
    reviews_new: int = Field(0, description="Reviews read for the first time (reviews).")


def lead_hunter_signal() -> ad_leads.Note | None:
    """Lead Hunter's hand-over for people ads bring (``mos.leads.api.note_contact_signal``,
    as ``mos.orchestration.activities`` finds it): looked up by name until it lands."""
    try:
        module = importlib.import_module("mos.leads.api")
    except ModuleNotFoundError:
        return None
    found = getattr(module, "note_contact_signal", None)
    return cast(ad_leads.Note, found) if callable(found) else None


@router.post(
    "/brands/{brand_id}/integrations/{account_id}/sync",
    response_model=SyncOut,
    status_code=201,
    responses={200: {"model": SyncOut, "description": "The same payload was already stored."}},
)
async def sync(
    account_id: UUID,
    body: SyncIn,
    response: Response,
    s: SyncData,
    maker: Maker,
    store: Store,
    limiter: Limiter,
) -> SyncOut:
    if body.window_end < body.window_start:
        raise ProblemError(422, "validation_failed", "window_end is before window_start")
    window = SyncWindow(body.window_start, body.window_end)
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get_account(session, s.brand_id, account_id)
        outcome = await service.sync(
            session, s.ctx, store, row, resource=body.resource, window=window, limiter=limiter
        )
        comments = None
        if outcome.ingest is not None and outcome.comments:
            comments = await community.ingest(
                session, s.ctx, row, outcome.ingest.run.id, outcome.comments
            )
        # What customers sent (a STOP's opt-out and suppression) and what Meta reported is
        # recorded as the system, as the scheduled sync does: the person only pressed Sync.
        platform = OrgContext(org_id=s.ctx.org_id, actor_type="system", actor_id=None)
        if outcome.ingest is not None and outcome.whatsapp_messages:
            comments = await whatsapp_inbox.ingest(
                session, platform, row, outcome.ingest.run.id, outcome.whatsapp_messages
            )
            chats = await ad_leads.keep_chat_starts(
                session, platform, row, outcome.whatsapp_messages
            )
            await ad_leads.hand_over(session, platform, chats, lead_hunter_signal())
        if outcome.ingest is not None and outcome.ad_leads:
            forms = await ad_leads.keep_form_leads(session, platform, row, outcome.ad_leads)
            await ad_leads.hand_over(session, platform, forms, lead_hunter_signal())
        if outcome.ingest is not None and outcome.whatsapp_statuses:
            await whatsapp_statuses.ingest(session, platform, row, outcome.whatsapp_statuses)
        if outcome.ingest is not None and body.resource == SEARCH_QUERY_PAGES:
            await query_pages.detect_after_sync(
                session, s.ctx, row.brand_id, outcome.ingest.run.data_source_id
            )
        if outcome.ingest is not None and body.resource == SEARCH_PAGES:
            await refreshes.detect_after_sync(
                session, s.ctx, row.brand_id, outcome.ingest.run.data_source_id
            )
        if outcome.ingest is not None and body.resource == whatsapp_costs.MESSAGES:
            # Broadcasts whose last reserved day passed settle to what was charged.
            await whatsapp_costs.sweep(session, s.ctx, row.id)
        reviews_new = 0
        if outcome.ingest is not None and outcome.reviews:
            reviews_new = (
                await reputation.ingest(session, s.ctx, row, outcome.ingest.run.id, outcome.reviews)
            ).new
        if outcome.ingest is not None and body.resource == SEARCH_QUERIES:
            await trends.detect_after_sync(
                session, s.ctx, row.brand_id, outcome.ingest.run.data_source_id
            )
        if outcome.ingest is not None and outcome.email_events:
            await email_events.ingest(session, s.ctx, row, outcome.email_events)
        if outcome.ingest is not None and outcome.whatsapp_templates is not None:
            await whatsapp_templates.mirror(session, s.ctx, row, outcome.whatsapp_templates)
    # Committed: the platform may drop what it handed over.
    await service.acknowledged(outcome)
    if outcome.problem is not None:
        raise outcome.problem
    assert outcome.ingest is not None  # noqa: S101 (set when there is no problem)
    run = outcome.ingest.run
    if not outcome.ingest.created:
        response.status_code = 200
    return SyncOut(
        sync_run_id=run.id,
        data_source_id=run.data_source_id,
        window_start=run.window_start,
        window_end=run.window_end,
        raw_sha256=run.raw_sha256,
        created=outcome.ingest.created,
        written=outcome.ingest.written,
        unchanged=outcome.ingest.unchanged,
        comments_new=comments.new if comments is not None else 0,
        reviews_new=reviews_new,
    )


class PagesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    urls: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(max_length=50)


@router.put("/brands/{brand_id}/integrations/{account_id}/pages", response_model=AccountOut)
async def track_pages(account_id: UUID, body: PagesIn, s: SyncData, maker: Maker) -> Any:
    """The pages an account reads beside its own numbers (backlog 6.3.2): full HTTPS
    addresses the account can read (a Search Console property's pages, say), at most the
    connector's limit. Reading numbers is not an external write, so no gateway action."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get_account(session, s.brand_id, account_id)
        return await service.track(session, s.ctx, row, body.urls)


# --- connecting with a sign-in -----------------------------------------------------------------


class SignInStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str = Field(min_length=1, max_length=40)


class SignInAccountOut(BaseModel):
    account_ref: str
    display_name: str
    detail: str
    connected_account_id: UUID | None = Field(
        description="The brand's connected account for it, if there is one."
    )


class SignInOut(BaseModel):
    id: UUID
    platform: str
    provider: str
    status: str = Field(description="started, signed_in, failed or expired.")
    scopes: list[str]
    expires_at: datetime = Field(
        description="Started: when the return from the provider stops being accepted. "
        "Signed in: until when accounts can be connected from it."
    )
    signed_in_at: datetime | None
    error: str | None
    accounts: list[SignInAccountOut]


class SignInStartOut(BaseModel):
    sign_in: SignInOut
    authorization_url: str = Field(description="Send the person here to sign in.")


class SignInCompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=2000)
    error: str | None = Field(default=None, min_length=1, max_length=200)


class SignInConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_ref: str = Field(min_length=1, max_length=200)
    idempotency_key: IdemKey | None = None


async def _sign_in_out(session: Any, row: IntegrationSignIn) -> SignInOut:
    connected = await sign_ins.connected_refs(session, row.brand_id, row.platform)
    return SignInOut(
        id=row.id,
        platform=row.platform,
        provider=row.provider,
        status=row.status,
        scopes=list(row.scopes),
        expires_at=row.expires_at,
        signed_in_at=row.signed_in_at,
        error=row.error,
        accounts=[
            SignInAccountOut(
                account_ref=a["account_ref"],
                display_name=a["display_name"],
                detail=a.get("detail", ""),
                connected_account_id=connected.get(a["account_ref"]),
            )
            for a in row.accounts
        ],
    )


@router.post(
    "/brands/{brand_id}/integrations/sign-ins", response_model=SignInStartOut, status_code=201
)
async def start_sign_in(
    body: SignInStartIn, s: Manage, maker: Maker, deps: SignIns
) -> SignInStartOut:
    async with tenant_session(s.ctx, maker) as session:
        row, url = await sign_ins.start(
            session, s.ctx, deps, s.brand_id, body.platform, datetime.now(UTC)
        )
        out = await _sign_in_out(session, row)
    return SignInStartOut(sign_in=out, authorization_url=url)


@router.get("/brands/{brand_id}/integrations/sign-ins/{sign_in_id}", response_model=SignInOut)
async def get_sign_in(sign_in_id: UUID, s: Manage, maker: Maker) -> SignInOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await sign_ins.get_sign_in(session, s.ctx, s.brand_id, sign_in_id)
        return await _sign_in_out(session, row)


@router.post(
    "/brands/{brand_id}/integrations/sign-ins/{sign_in_id}/complete", response_model=SignInOut
)
async def complete_sign_in(
    sign_in_id: UUID, body: SignInCompleteIn, s: Manage, maker: Maker, deps: SignIns
) -> SignInOut:
    """Called by the web app's callback page with what the provider sent back."""
    async with tenant_session(s.ctx, maker) as session:
        row = await sign_ins.get_sign_in(session, s.ctx, s.brand_id, sign_in_id)
        done = await sign_ins.complete(
            session,
            s.ctx,
            deps,
            row,
            state=body.state,
            code=body.code,
            error=body.error,
            now=datetime.now(UTC),
        )
        out = await _sign_in_out(session, done.sign_in)
    # Raised only after the session committed, so the failed sign-in is kept.
    if done.problem is not None:
        raise done.problem
    return out


@router.post(
    "/brands/{brand_id}/integrations/sign-ins/{sign_in_id}/connect",
    response_model=AccountOut,
    status_code=201,
    responses={200: {"model": AccountOut, "description": "Already connected with this sign-in."}},
)
async def connect_from_sign_in(
    sign_in_id: UUID,
    body: SignInConnectIn,
    response: Response,
    s: Manage,
    maker: Maker,
    store: Store,
    tokens: Tokens,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await sign_ins.get_sign_in(session, s.ctx, s.brand_id, sign_in_id)
        outcome = await sign_ins.connect_from(
            session,
            s.ctx,
            store,
            tokens,
            row,
            account_ref=body.account_ref,
            idempotency_key=body.idempotency_key,
            now=datetime.now(UTC),
        )
    if outcome.problem is None and not outcome.created:
        response.status_code = 200
    return _result(outcome)
