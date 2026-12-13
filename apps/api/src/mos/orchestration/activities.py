"""Activities: the IO of workflows. Each opens its own tenant session as the system actor
and calls the owning module's service, exactly as an API request would."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio import activity
from temporalio.exceptions import ApplicationError

from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import SyncWindow
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.integrations import service as integrations
from mos.orchestration.types import SyncReport, SyncRequest

# Problems worth another attempt later; anything else would fail the same way again.
_RETRYABLE = {"rate_limited", "platform_unavailable"}


def as_application_error(problem: ProblemError) -> ApplicationError:
    """Rate limits retry after the wait the platform or our limiter asked for."""
    retry_after = None
    if isinstance(problem.detail, dict) and "retry_after_seconds" in problem.detail:
        retry_after = timedelta(seconds=float(problem.detail["retry_after_seconds"]))
    return ApplicationError(
        problem.title,
        {"status": problem.status, "detail": problem.detail},
        type=problem.code,
        non_retryable=problem.code not in _RETRYABLE,
        next_retry_delay=retry_after,
    )


@dataclass
class SyncActivities:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None

    @activity.defn(name="integration_sync")
    async def sync(self, request: SyncRequest) -> SyncReport:
        ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
        window = SyncWindow(request.window_start, request.window_end)
        try:
            async with tenant_session(ctx, self.maker) as session:
                row = await integrations.get_account(session, request.brand_id, request.account_id)
                outcome = await integrations.sync(
                    session,
                    ctx,
                    self.store,
                    row,
                    resource=request.resource,
                    window=window,
                    limiter=self.limiter,
                )
        except ProblemError as problem:
            raise as_application_error(problem) from None
        # The session committed first, so an expired sign-in is recorded before we fail.
        if outcome.problem is not None:
            raise as_application_error(outcome.problem)
        assert outcome.ingest is not None  # noqa: S101 (set when there is no problem)
        ingest = outcome.ingest
        return SyncReport(
            sync_run_id=ingest.run.id,
            created=ingest.created,
            written=ingest.written,
            unchanged=ingest.unchanged,
        )
