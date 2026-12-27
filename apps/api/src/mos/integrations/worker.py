"""The connector worker step: the only caller of a connector's ``execute`` (CLAUDE.md
constraint 2). It runs an action the gateway allowed, given its execution token.

Order matters for safety: the account and rate limit are checked before the token is
redeemed (a refusal there leaves the token usable), and once redeemed every outcome is
recorded, including errors after sending, which become ``unknown`` rather than silently
retryable.

A publication names its account (``account_id``). When an earlier attempt's outcome is
unknown, the next attempt reads first (``reconcile``): if the platform already has the post,
that is recorded as the result and nothing is sent again (backlog 5.3.2). A CMS is read the
same way for a site change (``find_made``, backlog 6.1.4), the WhatsApp Business Platform
for a template submission (6.6.1), and an ad platform for a campaign by its tag (7.4.2).

An email batch (``send_batch``, backlog 6.5.5) is one execution of a batched ``email.send``:
the provider is never asked twice for a message, and a batch whose outcome is unknown leaves
each of its messages unknown, settled later by the provider's events. A WhatsApp broadcast's
batch of template messages (``send_templates``, 6.6.2) goes the same way.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors import notices, sitemaps
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    Account,
    AdsConnector,
    ApprovedAction,
    AuthExpiredError,
    Connector,
    CrmRecord,
    CrmWriter,
    EmailMessage,
    EmailSender,
    ExecutionResult,
    MessageResult,
    PermanentError,
    Publisher,
    RateLimitedError,
    SiteConnector,
    TemplateMessage,
    TransientError,
    Verification,
    WhatsAppConnector,
)
from mos.core.db import OrgContext, commit_step
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations.credentials import CredentialAccess, access_token, call_prover
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import (
    EXPIRED,
    TokenConfig,
    _changed,
    connector_for,
    platform_account,
)

logger = logging.getLogger("mos.integrations.worker")


def _request_id(token: str) -> UUID | None:
    return execution.request_id_of(token)


async def _account(session: AsyncSession, request: ActionRequest) -> IntegrationAccount | None:
    rows = await session.scalars(
        select(IntegrationAccount)
        .where(
            IntegrationAccount.brand_id == request.brand_id,
            IntegrationAccount.channel == request.channel,
            IntegrationAccount.status == "connected",
        )
        .order_by(IntegrationAccount.connected_at)
    )
    for row in rows:
        if request.action_type in connector_for(row.platform).profile.actions:
            return row
    return None


async def _named(
    session: AsyncSession, request: ActionRequest, account_id: UUID
) -> IntegrationAccount | None:
    row = await session.get(IntegrationAccount, account_id)
    if (
        row is None
        or row.brand_id != request.brand_id
        or row.channel != request.channel
        or row.status != "connected"
        or request.action_type not in connector_for(row.platform).profile.actions
    ):
        return None
    return row


@dataclass(frozen=True)
class Executed:
    execution: ActionExecution
    # The post's public address when the platform's read gave one.
    url: str | None = None
    # An earlier attempt began this send and the worker stopped before it recorded the
    # answer, and this platform can't be read to say whether it went: the caller holds it
    # as unknown for a person to check, and never sends it again by itself (t5-02).
    unchecked: bool = False


# The outcome kept for a send an earlier attempt began but never recorded.
STOPPED = "the worker stopped while it was sending"
# What the caller shows for an ``unchecked`` send.
UNCHECKED = (
    "Outcome unknown: the worker stopped while it was sending, and the platform can't be "
    "asked whether it went. Check the account before sending it again."
)
# How long a caller waits when another attempt is sending the same action right now.
IN_FLIGHT_WAIT_SECONDS = 30.0


# What an item says when its workflow stopped trying after a long outage (t5-01): nothing
# was sent, or it may have been.
GAVE_UP = (
    "We stopped trying after a long outage on our side. Nothing was sent: ask again when "
    "you are ready."
)
GAVE_UP_UNKNOWN = (
    "We stopped trying after a long outage on our side, and it may have gone out. Check the "
    "account before sending it again."
)


async def may_have_gone(session: AsyncSession, request_id: UUID | None) -> bool:
    """The request's send was begun and not refused: the platform may have it."""
    if request_id is None:
        return False
    found = await session.scalar(
        select(ActionExecution.id).where(
            ActionExecution.action_request_id == request_id,
            ActionExecution.status != "failed",
        )
    )
    return found is not None


def can_read(connector: Connector) -> bool:
    """The platform can be read for what an earlier send made (``reconcile`` below)."""
    profile = connector.profile
    return (
        profile.publishing is not None
        or profile.website is not None
        or profile.whatsapp is not None
        or profile.ads is not None
    )


async def _begun(session: AsyncSession, request: ActionRequest) -> ActionExecution | None:
    """The send of this request that an earlier attempt began and committed but never
    recorded. While that attempt is alive it holds the execution's row lock (taken after its
    first commit), so a locked row means "still sending": the caller tries again shortly."""
    found = await session.scalar(
        select(ActionExecution.id).where(
            ActionExecution.action_request_id == request.id,
            ActionExecution.batch == 0,
            ActionExecution.status == "executing",
        )
    )
    if found is None:
        return None
    locked = await session.scalar(
        select(ActionExecution)
        .where(ActionExecution.id == found)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ProblemError(
            429,
            "in_flight",
            "an earlier attempt is sending this right now",
            {"retry_after_seconds": IN_FLIGHT_WAIT_SECONDS},
        )
    return locked if locked.status == "executing" else None


async def stopped_send(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, request: ActionRequest
) -> ActionExecution | None:
    """The send of ``request`` an earlier attempt began and committed, then died before it
    recorded the answer: recorded ``unknown`` now (``STOPPED``), so it is read for, or
    checked by a person, and never sent again blindly. None when there is none. Raises 429
    ``in_flight`` while the earlier attempt is still alive."""
    stopped = await _begun(session, request)
    if stopped is None:
        return None
    return await execution.record(
        session,
        ctx,
        store,
        execution.Redeemed(execution.sent_action(request, stopped), stopped, request),
        ExecutionResult("unknown", None, b"", STOPPED),
        None,
    )


async def execute_allowed(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
    *,
    account_id: UUID | None = None,
    reconcile: bool = False,
) -> ActionExecution:
    done = await execute(
        session, ctx, store, tokens, token, limiter, account_id=account_id, reconcile=reconcile
    )
    return done.execution


async def execute(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
    *,
    account_id: UUID | None = None,
    reconcile: bool = False,
    recipient: str | None = None,
    credentials: CredentialAccess | None = None,
    steps: bool = False,
    media_urls: tuple[str, ...] = (),
) -> Executed:
    """Redeem one execution token and send it once through the account. A platform reached
    with a person's sign-in (Search Console) is sent only with ``credentials``, which open
    the access token for this one call. ``media_urls`` are short-lived links to the post's
    files for a platform that fetches them itself (Meta), for this one call.

    With ``steps`` (the session is a ``stepped_session``) the redeemed execution is
    committed before the platform is called, with everything the caller did before it, so
    a worker killed during the call leaves an ``executing`` execution behind. The next
    attempt finds it here and records it ``unknown`` instead of sending again: where the
    platform can be read, the caller's next attempt reads it (``reconcile``) before sending;
    where it can't, the result is ``unchecked`` and a person checks (t5-02)."""
    request_id = _request_id(token)
    request = await session.get(ActionRequest, request_id) if request_id else None
    if request is None:
        # Let redemption produce the precise error for a bad token.
        await execution.redeem(session, ctx, tokens.key, token)
        raise ProblemError(403, "token_invalid", "execution token is not valid")
    row = (
        await _account(session, request)
        if account_id is None
        else await _named(session, request, account_id)
    )
    if row is None:
        raise ProblemError(409, "integration_not_connected", "no connected account can do this")
    connector = connector_for(row.platform)
    provider = connector.profile.credential_provider
    if provider is not None and credentials is None:
        raise ProblemError(
            409, "execute_in_worker", f"{row.platform} is reached with a sign-in, in the worker"
        )
    stopped = await stopped_send(session, ctx, store, request)
    if stopped is not None:
        return Executed(stopped, unchecked=not can_read(connector))
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )

    redeemed = await execution.redeem(session, ctx, tokens.key, token)
    if steps:
        # "Being sent" is kept before the call; the row lock taken again marks this attempt
        # alive until it records the answer (see _begun).
        await commit_step(session, ctx)
        await session.execute(
            select(ActionExecution.id)
            .where(ActionExecution.id == redeemed.execution.id)
            .with_for_update()
        )
    if recipient is not None:
        # A one-to-one message's address, from the brand's contacts for this call only.
        redeemed = replace(redeemed, action=replace(redeemed.action, recipient=recipient))
    if media_urls:
        redeemed = replace(redeemed, action=replace(redeemed.action, media_urls=media_urls))
    account = await platform_account(session, row)
    started = datetime.now(UTC)
    try:
        if provider is not None and credentials is not None:
            opened = await access_token(session, ctx, credentials, row, provider, started)
            account = replace(
                account, access_token=opened, prove=call_prover(credentials, provider)
            )
        found = None
        if reconcile and connector.profile.publishing is not None:
            # Read before sending again: platforms take no idempotency key.
            found = await cast("Publisher", connector).find_published(account, redeemed.action)
        elif reconcile and connector.profile.website is not None:
            found = await cast("SiteConnector", connector).find_made(account, redeemed.action)
        elif reconcile and connector.profile.whatsapp is not None:
            found = await cast("WhatsAppConnector", connector).find_made(account, redeemed.action)
        elif reconcile and connector.profile.ads is not None:
            found = await cast("AdsConnector", connector).find_made(account, redeemed.action)
        result = found or await connector.execute(account, redeemed.action)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        result = ExecutionResult("failed", None, b"", str(exc))
    except AuthExpiredError:
        row.status = "expired"
        row.last_error = EXPIRED
        await audit.record(session, ctx, "integration.expired", "integration_account", row.id, {})
        await _changed(session, ctx, row, "integration.expired")
        result = ExecutionResult("failed", None, b"", "credential expired")
    except PermanentError as exc:
        result = ExecutionResult("failed", None, b"", str(exc)[:500])
    except TransientError as exc:
        result = ExecutionResult("unknown", None, b"", f"transient error: {str(exc)[:400]}")
    except Exception as exc:
        # The request may have reached the platform: record "unknown" for reconciliation
        # instead of rolling back, which would make the token usable again.
        logger.exception("connector execute failed", extra={"platform": row.platform})
        result = ExecutionResult("unknown", None, b"", f"unexpected {type(exc).__name__}")
    verification = (
        await connector.verify_execution(account, redeemed.action, result)
        if result.status == "succeeded"
        else None
    )
    if (
        verification is not None
        and verification.verified
        and connector.profile.website is not None
        and redeemed.action.action_type == "website.publish_new_page"
        and not redeemed.action.payload.get("unpublish")
    ):
        # A new page is published only once the CMS's own sitemap lists it (6.9.4).
        verification = await sitemaps.confirm_listed(
            cast("SiteConnector", connector), account, verification, started
        )
    recorded = await execution.record(session, ctx, store, redeemed, result, verification)
    return Executed(recorded, verification.url if verification is not None else None)


@dataclass(frozen=True)
class BatchSent:
    execution: ActionExecution
    # One per message, in order; empty when the provider refused the batch before sending.
    results: tuple[MessageResult, ...]


def _batch_result(
    count: int, results: tuple[MessageResult, ...]
) -> tuple[ExecutionResult, Verification | None]:
    """The batch as one execution: unknown if any message is, failed if none was sent. The
    raw answer names message keys and outcomes, never an address or a number."""
    raw = json.dumps(
        [
            {"key": r.key, "status": r.status, "provider_ref": r.provider_ref, "error": r.error}
            for r in results
        ],
        sort_keys=True,
    ).encode()
    statuses = [r.status for r in results]
    if "unknown" in statuses:
        return ExecutionResult("unknown", None, raw, "the provider did not answer for some"), None
    sent = statuses.count("sent")
    if sent == 0:
        return ExecutionResult("failed", None, raw, "the provider sent none of the messages"), None
    detail = f"the provider took {sent} of {count} messages; delivery comes by events"
    return ExecutionResult("succeeded", None, raw), Verification(True, detail)


Sends = Callable[[Connector, Account, ApprovedAction], Awaitable[tuple[MessageResult, ...]]]


async def _batch(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None,
    account_id: UUID,
    keys: tuple[str, ...],
    sends: Sends,
    able: Callable[[Connector], bool],
    refusal: tuple[str, str],
) -> BatchSent:
    """One batch of a batched action through the account it names: checked, redeemed and
    sent once, every outcome recorded."""
    request_id = _request_id(token)
    request = await session.get(ActionRequest, request_id) if request_id else None
    if request is None:
        await execution.redeem(session, ctx, tokens.key, token)
        raise ProblemError(403, "token_invalid", "execution token is not valid")
    row = await _named(session, request, account_id)
    if row is None:
        raise ProblemError(409, "integration_not_connected", "no connected account can do this")
    connector = connector_for(row.platform)
    if not able(connector):
        raise ProblemError(409, refusal[0], f"{row.platform} {refusal[1]}")
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )
    redeemed = await execution.redeem(session, ctx, tokens.key, token)
    account = await platform_account(session, row)
    results: tuple[MessageResult, ...] = ()
    refused: ExecutionResult | None = None
    try:
        results = await sends(connector, account, redeemed.action)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        refused = ExecutionResult("failed", None, b"", str(exc))
    except AuthExpiredError:
        row.status = "expired"
        row.last_error = EXPIRED
        await audit.record(session, ctx, "integration.expired", "integration_account", row.id, {})
        await _changed(session, ctx, row, "integration.expired")
        refused = ExecutionResult("failed", None, b"", "credential expired")
    except PermanentError as exc:
        refused = ExecutionResult("failed", None, b"", str(exc)[:500])
    except TransientError:
        # Some messages may have gone: every message of the batch is unknown, never resent.
        logger.warning("batch interrupted", extra={"platform": row.platform})
        results = tuple(MessageResult(k, "unknown", None, "no answer") for k in keys)
    except Exception:
        logger.exception("batch failed", extra={"platform": row.platform})
        results = tuple(MessageResult(k, "unknown", None, "no answer") for k in keys)
    if refused is not None:
        recorded = await execution.record(session, ctx, store, redeemed, refused, None)
        return BatchSent(recorded, ())
    by_key = {r.key: r for r in results}
    # A provider that answers for fewer messages than it was given leaves the rest unknown.
    ordered = tuple(by_key.get(k) or MessageResult(k, "unknown", None, "no answer") for k in keys)
    result, verification = _batch_result(len(keys), ordered)
    recorded = await execution.record(session, ctx, store, redeemed, result, verification)
    return BatchSent(recorded, ordered)


async def send_notice(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    sender: notices.NoticeSender,
    *,
    recipient: str,
) -> BatchSent:
    """Sends one allowed notice to a member of the team (``email.approval_digest``,
    backlog I.1.3) through the platform's own sender, once. The person's address is given
    for this call only: it is not in the request, the stored answer or the audit log."""
    request_id = _request_id(token)
    request = await session.get(ActionRequest, request_id) if request_id else None
    if request is None:
        await execution.redeem(session, ctx, tokens.key, token)
        raise ProblemError(403, "token_invalid", "execution token is not valid")
    if request.action_type not in notices.ACTIONS:
        raise ProblemError(409, "not_a_notice", f"{request.action_type} is not sent as a notice")
    redeemed = await execution.redeem(session, ctx, tokens.key, token)
    action = replace(redeemed.action, recipient=recipient)
    key = action.idempotency_key
    try:
        result = await sender.send(action)
    except (RateLimitedError, PermanentError) as exc:
        # Nothing went: recorded as failed with the reason.
        refused = ExecutionResult("failed", None, b"", str(exc)[:500])
        recorded = await execution.record(session, ctx, store, redeemed, refused, None)
        return BatchSent(recorded, ())
    except Exception:
        logger.exception("notice failed", extra={"sender": sender.name})
        result = MessageResult(key, "unknown", None, "no answer")
    outcome, verification = _batch_result(1, (result,))
    recorded = await execution.record(session, ctx, store, redeemed, outcome, verification)
    return BatchSent(recorded, (result,))


async def send_batch(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
    *,
    account_id: UUID,
    messages: tuple[EmailMessage, ...],
) -> BatchSent:
    """Sends one batch of an allowed ``email.send`` through its provider account."""

    async def sends(
        connector: Connector, account: Account, action: ApprovedAction
    ) -> tuple[MessageResult, ...]:
        return await cast("EmailSender", connector).send(account, action, messages)

    return await _batch(
        session,
        ctx,
        store,
        tokens,
        token,
        limiter,
        account_id,
        tuple(m.key for m in messages),
        sends,
        lambda c: c.profile.email is not None,
        ("not_an_email_provider", "does not send email"),
    )


async def upsert_contacts(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
    *,
    account_id: UUID,
    records: tuple[CrmRecord, ...],
) -> BatchSent:
    """Writes an allowed ``integration.crm_sync`` to its CRM account (growth EG.5): the
    addresses reach the connector only here, never the request."""

    async def sends(
        connector: Connector, account: Account, action: ApprovedAction
    ) -> tuple[MessageResult, ...]:
        return await cast("CrmWriter", connector).upsert_contacts(account, action, records)

    return await _batch(
        session,
        ctx,
        store,
        tokens,
        token,
        limiter,
        account_id,
        tuple(r.key for r in records),
        sends,
        lambda c: "integration.crm_sync" in c.profile.actions,
        ("not_a_crm", "is not a CRM"),
    )


async def send_templates(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
    *,
    account_id: UUID,
    messages: tuple[TemplateMessage, ...],
) -> BatchSent:
    """Sends one batch of an allowed ``whatsapp.broadcast`` through its WhatsApp account
    (backlog 6.6.2): the numbers reach the connector only here, never the request."""

    async def sends(
        connector: Connector, account: Account, action: ApprovedAction
    ) -> tuple[MessageResult, ...]:
        return await cast("WhatsAppConnector", connector).send_templates(account, action, messages)

    return await _batch(
        session,
        ctx,
        store,
        tokens,
        token,
        limiter,
        account_id,
        tuple(m.key for m in messages),
        sends,
        lambda c: c.profile.whatsapp is not None,
        ("not_a_whatsapp_account", "does not send WhatsApp messages"),
    )
