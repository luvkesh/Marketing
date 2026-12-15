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
each of its messages unknown, settled later by the provider's events.
"""

import json
import logging
from dataclasses import dataclass, replace
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    AdsConnector,
    AuthExpiredError,
    EmailMessage,
    EmailSender,
    ExecutionResult,
    MessageResult,
    PermanentError,
    Publisher,
    RateLimitedError,
    SiteConnector,
    TransientError,
    Verification,
    WhatsAppConnector,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig, _changed, account_for, connector_for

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
) -> Executed:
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
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )

    redeemed = await execution.redeem(session, ctx, tokens.key, token)
    if recipient is not None:
        # A one-to-one message's address, from the brand's contacts for this call only.
        redeemed = replace(redeemed, action=replace(redeemed.action, recipient=recipient))
    account = account_for(row)
    try:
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
        row.last_error = "credential expired"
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
    recorded = await execution.record(session, ctx, store, redeemed, result, verification)
    return Executed(recorded, verification.url if verification is not None else None)


@dataclass(frozen=True)
class BatchSent:
    execution: ActionExecution
    # One per message, in order; empty when the provider refused the batch before sending.
    results: tuple[MessageResult, ...]


def _batch_result(
    messages: tuple[EmailMessage, ...], results: tuple[MessageResult, ...]
) -> tuple[ExecutionResult, Verification | None]:
    """The batch as one execution: unknown if any message is, failed if none was sent. The
    raw answer names message keys and outcomes, never an address."""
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
        return ExecutionResult("failed", None, raw, "the provider refused every message"), None
    detail = f"the provider took {sent} of {len(messages)} messages; delivery comes by events"
    return ExecutionResult("succeeded", None, raw), Verification(True, detail)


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
    request_id = _request_id(token)
    request = await session.get(ActionRequest, request_id) if request_id else None
    if request is None:
        await execution.redeem(session, ctx, tokens.key, token)
        raise ProblemError(403, "token_invalid", "execution token is not valid")
    row = await _named(session, request, account_id)
    if row is None:
        raise ProblemError(409, "integration_not_connected", "no connected account can do this")
    connector = connector_for(row.platform)
    if connector.profile.email is None:
        raise ProblemError(409, "not_an_email_provider", f"{row.platform} does not send email")
    if limiter is not None:
        wait = await limiter.try_acquire(
            row.platform, row.account_ref, connector.profile.rate_limit
        )
        if wait > 0:
            raise ProblemError(
                429, "rate_limited", "platform rate limit", {"retry_after_seconds": wait}
            )
    redeemed = await execution.redeem(session, ctx, tokens.key, token)
    account = account_for(row)
    results: tuple[MessageResult, ...] = ()
    refused: ExecutionResult | None = None
    try:
        results = await cast("EmailSender", connector).send(account, redeemed.action, messages)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        refused = ExecutionResult("failed", None, b"", str(exc))
    except AuthExpiredError:
        row.status = "expired"
        row.last_error = "credential expired"
        await audit.record(session, ctx, "integration.expired", "integration_account", row.id, {})
        await _changed(session, ctx, row, "integration.expired")
        refused = ExecutionResult("failed", None, b"", "credential expired")
    except PermanentError as exc:
        refused = ExecutionResult("failed", None, b"", str(exc)[:500])
    except TransientError:
        # Some messages may have gone: every message of the batch is unknown, never resent.
        logger.warning("email batch interrupted", extra={"platform": row.platform})
        results = tuple(MessageResult(m.key, "unknown", None, "no answer") for m in messages)
    except Exception:
        logger.exception("email batch failed", extra={"platform": row.platform})
        results = tuple(MessageResult(m.key, "unknown", None, "no answer") for m in messages)
    if refused is not None:
        recorded = await execution.record(session, ctx, store, redeemed, refused, None)
        return BatchSent(recorded, ())
    by_key = {r.key: r for r in results}
    # A provider that answers for fewer messages than it was given leaves the rest unknown.
    ordered = tuple(
        by_key.get(m.key) or MessageResult(m.key, "unknown", None, "no answer") for m in messages
    )
    result, verification = _batch_result(messages, ordered)
    recorded = await execution.record(session, ctx, store, redeemed, result, verification)
    return BatchSent(recorded, ordered)
