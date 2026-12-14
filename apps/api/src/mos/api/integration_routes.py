"""Integrations: available connectors and a brand's connected accounts (backlog 2.5.x)."""

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, Store, brand_scope, require
from mos.connectors import registry as connectors
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import SyncWindow
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.integrations import service
from mos.integrations.service import Outcome, TokenConfig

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


class ConnectorOut(BaseModel):
    platform: str
    version: str
    channel: str
    simulated: bool
    sync_resources: list[str]
    metrics: list[str]
    actions: list[str]
    unavailable_markets: list[str]
    connectable: bool = Field(description="False until the platform's sign-in flow is built.")


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors(ctx: OrgRead) -> list[ConnectorOut]:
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
            connectable=p.simulated,
        )
        for p in (c.profile for c in connectors.connectors().values())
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


@router.post("/brands/{brand_id}/integrations/{account_id}/revoke", response_model=AccountOut)
async def revoke(
    account_id: UUID, body: RevokeIn, s: Manage, maker: Maker, store: Store, tokens: Tokens
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get_account(session, s.brand_id, account_id)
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
    )
