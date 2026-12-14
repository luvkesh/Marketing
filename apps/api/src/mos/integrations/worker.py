"""The connector worker step: the only caller of a connector's ``execute`` (CLAUDE.md
constraint 2). It runs an action the gateway allowed, given its execution token.

Order matters for safety: the account and rate limit are checked before the token is
redeemed (a refusal there leaves the token usable), and once redeemed every outcome is
recorded, including errors after sending, which become ``unknown`` rather than silently
retryable.

A publication names its account (``account_id``). When an earlier attempt's outcome is
unknown, the next attempt reads first (``reconcile``): if the platform already has the post,
that is recorded as the result and nothing is sent again (backlog 5.3.2). A CMS is read the
same way for a site change (``find_made``, backlog 6.1.4).
"""

import logging
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    AuthExpiredError,
    ExecutionResult,
    PermanentError,
    Publisher,
    RateLimitedError,
    SiteConnector,
    TransientError,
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
    parts = token.split(".")
    try:
        return UUID(parts[1]) if len(parts) == 4 else None
    except ValueError:
        return None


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
    account = account_for(row)
    try:
        found = None
        if reconcile and connector.profile.publishing is not None:
            # Read before sending again: platforms take no idempotency key.
            found = await cast("Publisher", connector).find_published(account, redeemed.action)
        elif reconcile and connector.profile.website is not None:
            found = await cast("SiteConnector", connector).find_made(account, redeemed.action)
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
