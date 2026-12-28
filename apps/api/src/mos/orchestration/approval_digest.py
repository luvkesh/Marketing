"""The ``ApprovalDigest`` workflow (backlog I.1.3): sends one queued approval digest; and
``DailyGrowNotice``, which sends one queued morning email of The Daily Grow the same way
(``notices.daily_grow.queued``, ``mos.notices.sending.send_daily``).

Started by the outbox relay from ``notices.digest.queued``, once per digest. One activity
on the connectors pool does it all in one transaction (``mos.notices.sending.send``): it
checks the digest again, redeems the gateway's execution token and gives the notice to the
platform's sender once. Every outcome is final, so the activity is tried once: a crash
after the token was redeemed leaves the digest queued and unsendable (the token is used),
which a second try could only report, never resend.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.connectors.notices import NoticeSender
    from mos.core.db import OrgContext, tenant_session
    from mos.core.storage import ObjectStore
    from mos.integrations.service import TokenConfig
    from mos.notices import sending
    from mos.orchestration.queues import sibling

SEND_TIMEOUT: Final = timedelta(minutes=2)
# Database trouble before anything was sent is tried again; the engine makes a second
# send impossible (the token is single-use, the row is locked and read again).
_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=5), maximum_attempts=3)


class ApprovalDigestRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    digest_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"approval-digest:{self.digest_id}"


class ApprovalDigestReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    reason: str | None = None


class DailyGrowNoticeRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    notice_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"daily-grow-notice:{self.notice_id}"


@dataclass
class ApprovalDigestActivities:
    """Sending a digest (connectors pool: the only place with execution tokens)."""

    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    tokens: TokenConfig | None
    sender: NoticeSender | None
    whatsapp: NoticeSender | None = None

    @activity.defn(name="approval_digest_send")
    async def send(self, request: ApprovalDigestRequest) -> ApprovalDigestReport:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
        async with tenant_session(ctx, self.maker) as session:
            done = await sending.send(
                session,
                ctx,
                self.store,
                self.tokens,
                self.sender,
                request.digest_id,
                whatsapp=self.whatsapp,
            )
        return ApprovalDigestReport(status=done.status, reason=done.reason)

    @activity.defn(name="daily_grow_notice_send")
    async def send_daily(self, request: DailyGrowNoticeRequest) -> ApprovalDigestReport:
        if self.tokens is None:
            raise ApplicationError("execution tokens are not configured", type="publish_setup")
        ctx = OrgContext(org_id=request.org_id, actor_type="system", actor_id=None)
        async with tenant_session(ctx, self.maker) as session:
            done = await sending.send_daily(
                session, ctx, self.store, self.tokens, self.sender, request.notice_id
            )
        return ApprovalDigestReport(status=done.status, reason=done.reason)


@workflow.defn(name="ApprovalDigest")
class ApprovalDigestWorkflow:
    @workflow.run
    async def run(self, request: ApprovalDigestRequest) -> ApprovalDigestReport:
        report: ApprovalDigestReport = await workflow.execute_activity_method(
            ApprovalDigestActivities.send,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=SEND_TIMEOUT,
            retry_policy=_RETRY,
        )
        return report


@workflow.defn(name="DailyGrowNotice")
class DailyGrowNoticeWorkflow:
    @workflow.run
    async def run(self, request: DailyGrowNoticeRequest) -> ApprovalDigestReport:
        report: ApprovalDigestReport = await workflow.execute_activity_method(
            ApprovalDigestActivities.send_daily,
            request,
            task_queue=sibling(workflow.info().task_queue, "connectors"),
            start_to_close_timeout=SEND_TIMEOUT,
            retry_policy=_RETRY,
        )
        return report
