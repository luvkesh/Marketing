"""Connect and revoke integration accounts through the Action Gateway.

Both are always-human gateway actions: a person with ``integrations.manage`` asks, the
gateway decides (pauses apply), an execution token is redeemed, and the outcome is stored
with the decision. Nothing here can be reached by an agent.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.budget import spend as budget_spend
from mos.connectors import oauth
from mos.connectors import registry as connectors
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    CommentDraft,
    Connector,
    EmailEvent,
    ExecutionResult,
    FormFactor,
    Health,
    InboundMessage,
    LeadRead,
    MessageStatus,
    PageReader,
    PermanentError,
    RateLimitedError,
    Realm,
    ReviewRead,
    SyncResult,
    SyncWindow,
    TemplateRead,
    TransientError,
    Verification,
    VitalsReader,
)
from mos.connectors.web_vitals import LAB_RESOURCE, AddressError, origin_of, page_url
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, budget_alerts, demotion, execution
from mos.governance import service as gateway
from mos.governance.gateway import IntegrationState
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations.credentials import CredentialAccess, access_token, call_prover
from mos.integrations.models import IntegrationAccount, IntegrationSignIn
from mos.measurement import anomalies, fatigue
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from mos.outbox import service as outbox
from mos.vault import service as vault

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TokenConfig:
    key: bytes
    ttl_seconds: int


@dataclass(frozen=True)
class SignedIn:
    """The completed sign-in an account is connected from (mos.integrations.sign_in)."""

    sign_in_id: UUID
    credential_id: UUID
    provider_name: str
    signed_in_at: datetime


@dataclass(frozen=True)
class Outcome:
    """What connect or revoke did. A refusal is returned, not raised, so the caller commits
    the gateway decision (and any failed execution) before reporting the problem."""

    account: IntegrationAccount | None
    created: bool = False
    problem: ProblemError | None = None


class AccountIntegrations:
    """The gateway's integration port, read from connected accounts."""

    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState:
        if channel is None:
            return "not_connected"
        accounts = list(
            await session.scalars(
                select(IntegrationAccount).where(
                    IntegrationAccount.brand_id == brand_id,
                    IntegrationAccount.channel == channel,
                    IntegrationAccount.status != "revoked",
                )
            )
        )
        connected = [a for a in accounts if a.status == "connected"]
        if any(action_type in connector_for(a.platform).profile.actions for a in connected):
            return "connected"
        if connected:
            return "scope_missing"
        if any(a.status == "expired" for a in accounts):
            return "token_expired"
        return "not_connected"


def connector_for(platform: str) -> Connector:
    try:
        return connectors.get(platform)
    except PermanentError:
        raise ProblemError(422, "unknown_platform", f"no connector for {platform!r}") from None


def _realm(value: str) -> Realm:
    if value == "live":
        return "live"
    if value == "demo":
        return "demo"
    if value == "test":
        return "test"
    raise ValueError(f"unknown realm {value!r}")


# What an account shows as its last problem once its sign-in expired.
EXPIRED = "The sign-in expired. Reconnect the account."


def account_for(row: IntegrationAccount, currency: str | None = None) -> Account:
    account = Account(
        row.organization_id,
        row.brand_id,
        row.account_ref,
        _realm(row.data_realm),
        tracked_urls=tuple(row.tracked_urls or ()),
    )
    return account if currency is None else replace(account, currency=currency)


async def practice_currency(session: AsyncSession, org_id: UUID, platform: str) -> str | None:
    """The currency a simulated platform's practice account starts in: the business's own
    (``organization.default_currency``, read under row-level security), so a USD or JPY
    business can try ads within its own budgets. A real platform reports its account's
    currency itself: None."""
    if not connector_for(platform).profile.simulated:
        return None
    found = await session.scalar(
        text("SELECT default_currency FROM organization WHERE id = :org"), {"org": org_id}
    )
    return found if isinstance(found, str) and len(found) == 3 else None


async def practice_time_zone(session: AsyncSession, brand_id: UUID, platform: str) -> str | None:
    """The time zone a simulated platform's practice account counts its days in: the
    brand's own, so its "today" and daily caps are the business's days. A real platform
    reports its account's zone itself: None."""
    if not connector_for(platform).profile.simulated:
        return None
    found = await session.scalar(
        text("SELECT timezone FROM brand WHERE id = :brand"), {"brand": brand_id}
    )
    return found if isinstance(found, str) and found else None


async def platform_account(session: AsyncSession, row: IntegrationAccount) -> Account:
    """The account a connector call is for (``account_for``), with a practice account's
    currency and time zone."""
    account = account_for(row, await practice_currency(session, row.organization_id, row.platform))
    zone = await practice_time_zone(session, row.brand_id, row.platform)
    return account if zone is None else replace(account, time_zone=zone)


def _refused(request: ActionRequest) -> ProblemError:
    if request.decision == "needs_approval":
        # Not a refusal: the request waits on Approvals, and once approved the same connect
        # or disconnect carries it out (``_asked_earlier``).
        return ProblemError(
            409,
            "approval_requested",
            "sent for approval; it waits on Approvals",
            {"action_request_id": str(request.id), "reasons": request.reasons},
        )
    status = 403 if request.decision == "deny" else 409
    return ProblemError(
        status,
        "action_not_allowed",
        f"the Action Gateway decided {request.decision}",
        {"action_request_id": str(request.id), "reasons": request.reasons},
    )


async def _asked_earlier(
    session: AsyncSession, req: gateway.ActionRequestIn
) -> ActionRequest | None:
    """An earlier request for exactly this connect or disconnect that a rule sent for
    approval and that has not been carried out yet: an approved one first, else one still
    waiting. Pressing Connect or Disconnect again carries out the approved one once (the
    execution's unique index keeps it once), or points at the waiting one, rather than
    asking for another approval that would wait in the same way."""
    candidates = await session.scalars(
        select(ActionRequest)
        .where(
            ActionRequest.brand_id == req.brand_id,
            ActionRequest.action_type == req.action_type,
            ActionRequest.payload_hash == gateway.payload_hash(req),
            ActionRequest.decision == "needs_approval",
            ~select(ActionExecution.id)
            .where(ActionExecution.action_request_id == ActionRequest.id)
            .exists(),
        )
        .order_by(ActionRequest.created_at.desc())
        .limit(20)
    )
    waiting: ActionRequest | None = None
    for request in candidates:
        approval = await approvals.for_request(session, request.id)
        status = approvals.effective_status(approval) if approval is not None else None
        if status == "approved":
            return request
        if status == "pending" and waiting is None:
            waiting = request
    return waiting


async def _decide_and_redeem(
    session: AsyncSession,
    ctx: OrgContext,
    tokens: TokenConfig,
    req: gateway.ActionRequestIn,
) -> execution.Redeemed | ProblemError:
    earlier = await _asked_earlier(session, req)
    if earlier is not None:
        approval = await approvals.for_request(session, earlier.id)
        if approval is not None and approvals.effective_status(approval) == "pending":
            return _refused(earlier)
        authorized = await approvals.authorize(session, ctx, earlier.id, gateway.payload_hash(req))
        if isinstance(authorized, ProblemError):
            return authorized
        token = execution.issue(
            tokens.key, ctx, authorized.request, tokens.ttl_seconds, authorized.approval
        )
        return await execution.redeem(session, ctx, tokens.key, token)
    submitted = await gateway.submit(
        session, ctx, req, gateway.user_requester(ctx), integrations=AccountIntegrations()
    )
    if submitted.request.decision != "allow":
        return _refused(submitted.request)
    token = execution.issue(tokens.key, ctx, submitted.request, tokens.ttl_seconds)
    return await execution.redeem(session, ctx, tokens.key, token)


async def list_accounts(session: AsyncSession, brand_id: UUID) -> list[IntegrationAccount]:
    return list(
        await session.scalars(
            select(IntegrationAccount)
            .where(IntegrationAccount.brand_id == brand_id)
            .order_by(IntegrationAccount.created_at, IntegrationAccount.id)
        )
    )


async def get_account(
    session: AsyncSession, brand_id: UUID, account_id: UUID
) -> IntegrationAccount:
    row = await session.get(IntegrationAccount, account_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("integration")
    return row


async def connect(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    brand_id: UUID,
    *,
    platform: str,
    account_ref: str,
    display_name: str,
    idempotency_key: str | None = None,
    sign_in: SignedIn | None = None,
) -> Outcome:
    """Connect an account. Connecting one that is already connected returns it, unless it
    is reconnected with a new sign-in."""
    connector = connector_for(platform)
    profile = connector.profile
    if not profile.simulated and not profile.deployment_access and sign_in is None:
        # Real platforms connect from a completed sign-in (mos.integrations.sign_in), but
        # those reached with the deployment's own role (Amazon SES), checked below.
        raise ProblemError(
            422, "oauth_required", f"{platform} connects with a sign-in; start one first"
        )
    existing = await session.scalar(
        select(IntegrationAccount).where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.platform == platform,
            IntegrationAccount.account_ref == account_ref,
        )
    )
    credential_id = sign_in.credential_id if sign_in is not None else None
    if (
        existing is not None
        and existing.status == "connected"
        and (sign_in is None or existing.credential_id == credential_id)
    ):
        return Outcome(existing)

    realm = "demo" if profile.simulated else "live"
    redeemed = await _decide_and_redeem(
        session,
        ctx,
        tokens,
        gateway.ActionRequestIn(
            brand_id=brand_id,
            action_type="integration.connect",
            department="governance",
            channel=profile.channel,
            idempotency_key=idempotency_key or f"integration.connect:{uuid7()}",
            target_ref={"platform": platform, "account_ref": account_ref},
            payload={
                "platform": platform,
                "account_ref": account_ref,
                "realm": realm,
                "display_name": display_name,
                **({"sign_in_id": str(sign_in.sign_in_id)} if sign_in is not None else {}),
            },
        ),
    )
    if isinstance(redeemed, ProblemError):
        return Outcome(existing, problem=redeemed)
    currency = await practice_currency(session, ctx.org_id, platform)
    account = Account(ctx.org_id, brand_id, account_ref, _realm(realm))
    if currency is not None:
        account = replace(account, currency=currency)
    zone = await practice_time_zone(session, brand_id, platform)
    if zone is not None:
        account = replace(account, time_zone=zone)
    if sign_in is not None:
        # The API cannot open the sealed tokens; the provider listing the account for this
        # sign-in is the check. The first sync confirms it can be read.
        health = Health(
            True,
            f"listed by {sign_in.provider_name} at sign-in ({sign_in.signed_in_at.isoformat()})",
        )
    else:
        health = await connector.verify_connection(account)
    raw = json.dumps({"ok": health.ok, "detail": health.detail}).encode()
    await execution.record(
        session,
        ctx,
        store,
        redeemed,
        ExecutionResult(
            "succeeded" if health.ok else "failed",
            account_ref,
            raw,
            None if health.ok else health.detail,
        ),
        Verification(health.ok, health.detail),
    )
    if not health.ok:
        # The decision and the failed execution are kept; no account is connected.
        if existing is not None:
            existing.status = "error"
            existing.last_error = health.detail[:500]
            await session.flush()
        # The platform's own reason goes in the detail, which the web shows to the person.
        refused = ProblemError(
            422, "connection_failed", "the platform did not accept the connection", health.detail
        )
        return Outcome(existing, problem=refused)

    source_id = existing.data_source_id if existing is not None else None
    if source_id is None and profile.sync_resources:
        source = await measurement.create_connector_source(
            session,
            ctx,
            brand_id,
            kind="simulated" if profile.simulated else (profile.source_kind or platform),
            connector=platform,
            name=display_name,
            channel=profile.channel,
            account_ref=account_ref,
            realm=realm,
            freshness_sla_hours=profile.freshness_sla_hours,
            settlement_days=profile.settlement_days,
        )
        source_id = source.id
    elif source_id is not None:
        await measurement.set_source_status(session, ctx, source_id, "active")

    now = datetime.now(UTC)
    assert ctx.user_id is not None  # noqa: S101 (gateway allows only people to connect)
    row = existing or IntegrationAccount(
        organization_id=ctx.org_id, brand_id=brand_id, platform=platform, account_ref=account_ref
    )
    row.channel = profile.channel
    row.display_name = display_name
    row.data_realm = realm
    row.status = "connected"
    row.data_source_id = source_id
    row.connected_by = ctx.user_id
    row.connected_at = now
    row.connect_action_id = redeemed.request.id
    row.revoked_by = row.revoked_at = row.revoke_action_id = None
    row.last_error = None
    previous_credential = row.credential_id
    row.credential_id = credential_id
    session.add(row)
    await session.flush()
    if previous_credential is not None and previous_credential != credential_id:
        await _drop_if_unused(session, ctx, previous_credential, "replaced by a new sign-in")
    await audit.record(
        session,
        ctx,
        "integration.connected",
        "integration_account",
        row.id,
        {
            "platform": platform,
            "realm": realm,
            "action_request_id": str(redeemed.request.id),
            **({"sign_in_id": str(sign_in.sign_in_id)} if sign_in is not None else {}),
        },
    )
    # The relay starts the account's scheduled syncs (AccountSync) on this event.
    await _changed(session, ctx, row, "integration.connected")
    return Outcome(row, created=True)


async def revoke(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    row: IntegrationAccount,
    *,
    idempotency_key: str | None = None,
) -> Outcome:
    if row.status == "revoked":
        raise ProblemError(409, "already_revoked", "this integration is already revoked")
    connector = connector_for(row.platform)
    redeemed = await _decide_and_redeem(
        session,
        ctx,
        tokens,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type="integration.revoke",
            department="governance",
            channel=row.channel,
            idempotency_key=idempotency_key or f"integration.revoke:{uuid7()}",
            target_ref={"integration_account_id": str(row.id), "platform": row.platform},
            payload={"platform": row.platform, "account_ref": row.account_ref},
        ),
    )
    if isinstance(redeemed, ProblemError):
        return Outcome(row, problem=redeemed)
    # The account leaves its sign-in. The last account to leave hands it to the connector
    # worker, which revokes the grant at the provider (unless another sign-in of the same
    # person uses it) and then deletes it; the simulated platform holds none.
    released = await _release_credential(session, ctx, row, redeemed.request.id)
    detail = "no platform grant held" if connector.profile.simulated else RELEASED[released]
    await execution.record(
        session,
        ctx,
        store,
        redeemed,
        ExecutionResult("succeeded", row.account_ref, json.dumps({"revoked": True}).encode()),
        Verification(True, detail),
    )
    row.status = "revoked"
    row.revoked_by = ctx.user_id
    row.revoked_at = datetime.now(UTC)
    row.revoke_action_id = redeemed.request.id
    if row.data_source_id is not None:
        await measurement.set_source_status(session, ctx, row.data_source_id, "revoked")
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.revoked",
        "integration_account",
        row.id,
        {"platform": row.platform, "action_request_id": str(redeemed.request.id)},
    )
    await _changed(session, ctx, row, "integration.revoked")
    return Outcome(row)


Released = Literal["none", "kept", "deleted", "released"]
RELEASED: dict[Released, str] = {
    "none": "no stored sign-in",
    "kept": "stored sign-in kept for other accounts",
    "deleted": "stored sign-in deleted",
    "released": (
        "stored sign-in handed to the connector worker, which revokes the grant at the "
        "provider unless another sign-in of the same person uses it, then deletes it"
    ),
}


async def _release_credential(
    session: AsyncSession, ctx: OrgContext, row: IntegrationAccount, action_request_id: UUID
) -> Released:
    """Detach the account from its sign-in, and let the sign-in go once no other account
    uses it."""
    credential_id = row.credential_id
    if credential_id is None:
        return "none"
    row.credential_id = None
    await session.flush()
    return await _drop_if_unused(
        session, ctx, credential_id, "integration revoked", action_request_id=action_request_id
    )


# Why a sign-in stopped connecting accounts: its last account was disconnected, so its
# tokens were deleted (or handed to the worker to withdraw at the provider).
SIGN_IN_ENDED = "accounts_disconnected"


async def _drop_if_unused(
    session: AsyncSession,
    ctx: OrgContext,
    credential_id: UUID,
    reason: str,
    *,
    action_request_id: UUID | None = None,
) -> Released:
    """Delete a sign-in no account uses any more. When a person revoked the last account
    (``action_request_id``) and the provider can withdraw the grant, the sign-in goes to the
    connector worker instead (``integration.sign_in_released``): only the worker can open it
    to revoke the grant, and it deletes the sign-in afterwards."""
    still_used = await session.scalar(
        select(IntegrationAccount.id)
        .where(IntegrationAccount.credential_id == credential_id)
        .limit(1)
    )
    if still_used is not None:
        return "kept"
    # A sign-in still open for connecting ends here: without its tokens it cannot connect
    # anything more, and the person signs in again instead.
    await session.execute(
        update(IntegrationSignIn)
        .where(
            IntegrationSignIn.credential_id == credential_id,
            IntegrationSignIn.status == "signed_in",
        )
        .values(status="expired", error=SIGN_IN_ENDED)
    )
    # A sign-in record keeps pointing at it for traceability; detach it first.
    await session.execute(
        update(IntegrationSignIn)
        .where(IntegrationSignIn.credential_id == credential_id)
        .values(credential_id=None)
    )
    status = await vault.status(session, credential_id)
    if status is None:
        return "none"
    provider = oauth.PROVIDERS.get(status.provider)
    revocable = provider is not None and provider.revoke_url is not None
    if action_request_id is not None and revocable and status.subject_known:
        await outbox.emit(
            session,
            ctx,
            "integration.sign_in_released",
            "integration_credential",
            credential_id,
            {"provider": status.provider, "action_request_id": str(action_request_id)},
            brand_id=status.brand_id,
        )
        return "released"
    await vault.destroy(session, ctx, credential_id, reason=reason)
    return "deleted"


async def _changed(
    session: AsyncSession, ctx: OrgContext, row: IntegrationAccount, event_type: str
) -> None:
    event = await outbox.emit(
        session,
        ctx,
        event_type,
        "integration_account",
        row.id,
        {"platform": row.platform, "status": row.status, "realm": row.data_realm},
        brand_id=row.brand_id,
    )
    if event_type == "integration.expired":
        # An integration anomaly (AUTONOMY_POLICY.md §7): what agents do through this
        # account's channel drops one level, once per expiry (backlog 8.4.2).
        await demotion.demote(
            session,
            ctx.org_id,
            row.brand_id,
            demotion.Trigger(
                "integration_anomaly",
                f"outbox_event:{event.id}",
                f"the {row.platform} sign-in for {row.channel} expired",
                (f"integration_account:{row.id}",),
            ),
            demotion.places(connector_for(row.platform).profile.actions, row.channel),
        )


@dataclass(frozen=True)
class ScheduledSync:
    """What an account's scheduled syncs do next (the AccountSync workflow)."""

    status: str
    # False ends them: the account was revoked, never connected, or reports no numbers.
    active: bool
    # True while connected. An expired account is not synced, but its source's freshness is
    # still reviewed, so the stale alert says it needs reconnecting.
    sync: bool
    resources: tuple[str, ...]
    window: SyncWindow | None
    interval_hours: int
    data_source_id: UUID | None
    # Read every couple of minutes up to today (``CapabilityProfile.fast_resources``).
    fast_resources: tuple[str, ...] = ()


async def scheduled_sync(
    session: AsyncSession, brand_id: UUID, account_id: UUID, today: date
) -> ScheduledSync:
    """The latest complete days, reaching back over the source's settlement window so
    numbers the platform revises are read again (re-syncing never double counts). A
    WhatsApp number's window runs up to today (its messages are read as they come)."""
    row = await get_account(session, brand_id, account_id)
    profile = connector_for(row.platform).profile
    source = await session.get(DataSource, row.data_source_id) if row.data_source_id else None
    if row.status in ("revoked", "error") or source is None or not profile.sync_resources:
        return ScheduledSync(
            row.status, False, False, (), None, profile.sync_interval_hours, row.data_source_id
        )
    # A WhatsApp number's messages, delivery statuses and STOPs happen now: they are read up
    # to and including today, or a customer's STOP waits a day and a broadcast reaches them.
    # Numbers are read for complete days only, as platforms keep revising today's.
    end = today if profile.whatsapp is not None else today - timedelta(days=1)
    window = SyncWindow(end - timedelta(days=max(source.settlement_days, 1)), end)
    return ScheduledSync(
        row.status,
        True,
        row.status == "connected",
        profile.sync_resources,
        window,
        profile.sync_interval_hours,
        source.id,
        profile.fast_resources,
    )


@dataclass(frozen=True)
class SyncOutcome:
    ingest: measurement.SyncIngest | None = None
    problem: ProblemError | None = None
    # Comments the sync read (resource ``post_comments``), for the community inbox to keep.
    comments: tuple[CommentDraft, ...] = ()
    # An email provider's events (resource ``email_events``), for mos.email to record.
    email_events: tuple[EmailEvent, ...] = ()
    # The connector's ``SyncResult.acknowledge``: the caller awaits ``acknowledged`` once
    # its session committed what the sync returned.
    acknowledge: Callable[[], Awaitable[None]] | None = None
    # Every message template of a WhatsApp account (resource ``message_templates``), for
    # mos.whatsapp to mirror; None when the sync read no templates.
    whatsapp_templates: tuple[TemplateRead, ...] | None = None
    # Messages customers sent a WhatsApp number (resource ``messages``), for the inbox.
    whatsapp_messages: tuple[InboundMessage, ...] = ()
    # What became of the messages the number sent (resource ``messages``), for mos.whatsapp.
    whatsapp_statuses: tuple[MessageStatus, ...] = ()
    # Reviews of the brand's listing or app (resource ``reviews``), for mos.reputation.
    reviews: tuple[ReviewRead, ...] = ()
    # Leads from the forms in an ad account's ads (resource ``ad_leads``), for mos.ads.
    ad_leads: tuple[LeadRead, ...] = ()


async def acknowledged(outcome: SyncOutcome) -> None:
    """Called once the caller's session committed the sync: the platform may drop what it
    handed over (Amazon SES events leave their queue). A failure is only logged: the
    platform hands the items over again and their ids make the second time a no-op."""
    if outcome.acknowledge is None or outcome.problem is not None or outcome.ingest is None:
        return
    try:
        await outcome.acknowledge()
    except Exception:
        logger.warning("sync not acknowledged; the platform will hand it over again")


async def sync(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    row: IntegrationAccount,
    *,
    resource: str,
    window: SyncWindow,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> SyncOutcome:
    """Read one window from the platform into measurement. Reading has no side effect at
    the platform, so it does not go through the Action Gateway. A platform reached with a
    sign-in syncs only in the connector worker, which holds ``credentials``."""
    if row.status != "connected":
        raise ProblemError(409, "integration_not_connected", f"integration is {row.status}")
    connector = connector_for(row.platform)
    if resource not in connector.profile.sync_resources:
        raise ProblemError(422, "unknown_resource", f"{row.platform} has no {resource!r}")
    provider = connector.profile.credential_provider
    if provider is not None and credentials is None:
        raise ProblemError(
            409,
            "sync_in_worker",
            f"{row.platform} is read with a sign-in, so it syncs on its schedule in the worker",
        )
    if row.data_source_id is None:
        raise ProblemError(409, "no_data_source", "this integration does not report numbers")
    source = await session.get(DataSource, row.data_source_id)
    if source is None:
        raise not_found("data source")
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )
    try:
        account = await platform_account(session, row)
        if provider is not None and credentials is not None:
            token = await access_token(session, ctx, credentials, row, provider, datetime.now(UTC))
            account = replace(account, access_token=token, prove=call_prover(credentials, provider))
        result = await connector.sync(account, resource, window)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        raise ProblemError(
            429,
            "rate_limited",
            "the platform asked us to slow down",
            {"retry_after_seconds": exc.retry_after_seconds},
        ) from None
    except AuthExpiredError:
        # Kept (committed by the caller) so the gateway sees the expiry from now on.
        row.status = "expired"
        row.last_error = EXPIRED
        await session.flush()
        await audit.record(session, ctx, "integration.expired", "integration_account", row.id, {})
        await _changed(session, ctx, row, "integration.expired")
        return SyncOutcome(
            problem=ProblemError(409, "integration_expired", "reconnect this account")
        )
    except TransientError as exc:
        raise ProblemError(503, "platform_unavailable", str(exc)[:300]) from None
    except PermanentError as exc:
        raise ProblemError(422, "sync_refused", str(exc)[:300]) from None
    ingest = await measurement.ingest_connector_sync(
        session, ctx, store, source, resource=resource, window=window, result=result
    )
    if result.ad_spend is not None:
        # The budget ledger keeps the same spend per campaign and day (backlog 7.1.3).
        await budget_spend.record(
            session,
            ctx,
            brand_id=row.brand_id,
            integration_account_id=row.id,
            channel=row.channel,
            realm=row.data_realm,
            sync_run_id=ingest.run.id,
            settlement_days=connector.profile.settlement_days,
            read=result.ad_spend,
        )
        await budget_alerts.after_use(session, ctx)
    if ingest.created and ingest.written:
        # Unusual days in what it wrote (backlog 8.3.1); in a savepoint, so the sync stays.
        await anomalies.after_sync(session, ctx, source.id, ingest.run.id)
        # Posts people are tiring of (backlog 8.3.2), in a savepoint too.
        await fatigue.after_sync(session, ctx, source.id, ingest.run.id)
    return SyncOutcome(
        ingest,
        comments=result.comments,
        email_events=result.email_events,
        acknowledge=result.acknowledge,
        whatsapp_templates=result.whatsapp_templates,
        whatsapp_messages=result.whatsapp_messages,
        whatsapp_statuses=result.whatsapp_statuses,
        reviews=result.reviews,
        ad_leads=result.ad_leads,
    )


async def read[T](
    session: AsyncSession,
    ctx: OrgContext,
    row: IntegrationAccount,
    call: Callable[[Connector, Account], Awaitable[T]],
    *,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> T:
    """One read from the platform for a person or a workflow (a site's address, its pages).
    Reading has no side effect at the platform, so, as with ``sync``, it does not go through
    the Action Gateway. A platform reached with a sign-in is read only in the connector
    worker, which holds ``credentials``. Nothing is stored here: an expired sign-in is
    reported, and the account's next sync marks it."""
    if row.status != "connected":
        raise ProblemError(409, "integration_not_connected", f"integration is {row.status}")
    connector = connector_for(row.platform)
    provider = connector.profile.credential_provider
    if provider is not None and credentials is None:
        raise ProblemError(
            409, "read_in_worker", f"{row.platform} is read with a sign-in, in the worker"
        )
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )
    account = await platform_account(session, row)
    try:
        if provider is not None and credentials is not None:
            token = await access_token(session, ctx, credentials, row, provider, datetime.now(UTC))
            account = replace(account, access_token=token, prove=call_prover(credentials, provider))
        return await call(connector, account)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        raise ProblemError(
            429,
            "rate_limited",
            "the platform asked us to slow down",
            {"retry_after_seconds": exc.retry_after_seconds},
        ) from None
    except AuthExpiredError:
        raise ProblemError(409, "integration_expired", "reconnect this account") from None
    except TransientError as exc:
        raise ProblemError(503, "platform_unavailable", str(exc)[:300]) from None
    except PermanentError as exc:
        raise ProblemError(422, "platform_refused", str(exc)[:300]) from None


# --- Core Web Vitals (backlog 6.3.1) -----------------------------------------------------------


def _vitals(row: IntegrationAccount) -> tuple[VitalsReader, int]:
    connector = connector_for(row.platform)
    vitals = connector.profile.web_vitals
    if vitals is None:
        raise ProblemError(422, "not_web_vitals", f"{row.platform} does not read Core Web Vitals")
    return cast("VitalsReader", connector), vitals.max_tracked


def _page_rule(row: IntegrationAccount) -> tuple[Callable[[str], str], int]:
    """How an account checks a page it is asked to read, and how many it reads: a Core Web
    Vitals account reads pages of its origin; a page numbers account (Search Console,
    Google Analytics; backlog 6.3.2) reads the pages its connector allows."""
    connector = connector_for(row.platform)
    pages = connector.profile.page_numbers
    if pages is not None:
        reader = cast("PageReader", connector)
        return (lambda value: reader.page_address(row.account_ref, value)), pages.max_tracked
    if connector.profile.web_vitals is None:
        raise ProblemError(422, "no_page_reads", f"{row.platform} reads no single pages")
    _, limit = _vitals(row)
    origin = origin_of(row.account_ref)
    return (lambda value: page_url(origin, value)), limit


async def track(
    session: AsyncSession, ctx: OrgContext, row: IntegrationAccount, urls: list[str]
) -> IntegrationAccount:
    """Set the pages an account reads beside its own numbers: for Core Web Vitals, HTTPS
    addresses on the origin (paths such as "/flights" are pages of the origin); for page
    numbers, the pages its connector allows. No query or fragment, at most the connector's
    limit."""
    rule, limit = _page_rule(row)
    if row.status == "revoked":
        raise ProblemError(409, "integration_not_connected", "this account is revoked")
    pages: list[str] = []
    for value in urls:
        try:
            page = rule(value)
        except AddressError as exc:
            raise ProblemError(422, "invalid_page", str(exc), {"url": value[:200]}) from None
        if page not in pages:
            pages.append(page)
    if len(pages) > limit:
        raise ProblemError(422, "too_many_pages", f"at most {limit} pages are read each day")
    if pages == list(row.tracked_urls or ()):
        return row
    row.tracked_urls = pages
    await session.flush()
    await audit.record(
        session,
        ctx,
        "integration.pages_tracked",
        "integration_account",
        row.id,
        {"platform": row.platform, "pages": pages},
    )
    return row


async def lab_run(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    row: IntegrationAccount,
    *,
    url: str,
    form_factor: FormFactor,
    limiter: RateLimiter | None = None,
) -> measurement.SyncIngest:
    """One lab run of a page on the account's origin, stored in measurement with the
    service's answer. It reads the page as any visitor would and changes nothing, so it is
    not an Action Gateway action."""
    connector, _ = _vitals(row)
    if connector.profile.web_vitals is None or not connector.profile.web_vitals.lab:
        raise ProblemError(422, "no_lab_runs", f"{row.platform} has no lab runs")
    origin = origin_of(row.account_ref)
    try:
        page = origin if url.strip() == origin else page_url(origin, url)
    except AddressError as exc:
        raise ProblemError(422, "invalid_page", str(exc), {"url": url[:200]}) from None
    if row.data_source_id is None:
        raise ProblemError(409, "no_data_source", "this integration does not report numbers")
    source = await session.get(DataSource, row.data_source_id)
    if source is None:
        raise not_found("data source")

    async def run(found: Connector, account: Account) -> SyncResult:
        return await cast("VitalsReader", found).lab_run(account, page, form_factor)

    result = await read(session, ctx, row, run, limiter=limiter)
    days = sorted({o.period_end for o in result.observations})
    if not days:
        raise ProblemError(502, "connector_output_invalid", "the lab run reported nothing")
    return await measurement.ingest_connector_sync(
        session,
        ctx,
        store,
        source,
        resource=LAB_RESOURCE,
        window=SyncWindow(days[0], days[-1]),
        result=result,
    )
