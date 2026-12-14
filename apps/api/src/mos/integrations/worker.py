"""The connector worker step: the only caller of a connector's ``execute`` (CLAUDE.md
constraint 2). It runs an action the gateway allowed, given its execution token.

Order matters for safety: the account and rate limit are checked before the token is
redeemed (a refusal there leaves the token usable), and once redeemed every outcome is
recorded, including errors after sending, which become ``unknown`` rather than silently
retryable.
"""

import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    AuthExpiredError,
    ExecutionResult,
    PermanentError,
    RateLimitedError,
    TransientError,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance.models import ActionExecution, ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig, account_for, connector_for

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


async def execute_allowed(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    token: str,
    limiter: RateLimiter | None = None,
) -> ActionExecution:
    request_id = _request_id(token)
    request = await session.get(ActionRequest, request_id) if request_id else None
    if request is None:
        # Let redemption produce the precise error for a bad token.
        await execution.redeem(session, ctx, tokens.key, token)
        raise ProblemError(403, "token_invalid", "execution token is not valid")
    row = await _account(session, request)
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
        result = await connector.execute(account, redeemed.action)
    except RateLimitedError as exc:
        if limiter is not None:
            await limiter.block(row.platform, row.account_ref, exc.retry_after_seconds)
        result = ExecutionResult("failed", None, b"", str(exc))
    except AuthExpiredError:
        row.status = "expired"
        row.last_error = "credential expired"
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
    return await execution.record(session, ctx, store, redeemed, result, verification)
