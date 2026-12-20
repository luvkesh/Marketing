"""Sending a queued approval digest (backlog I.1.3). Kept apart from ``digest`` because it
redeems an execution token and calls the connector worker, which scheduled task kinds (read
by agent context) must not import."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.notices import NoticeSender
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance.models import ActionRequest
from mos.iam import service as iam
from mos.iam.models import AppUser
from mos.integrations import worker
from mos.integrations.service import TokenConfig
from mos.notices import phone as phones
from mos.notices.digest import waiting_for
from mos.notices.models import ApprovalDigest


@dataclass(frozen=True)
class Sent:
    status: str
    reason: str | None = None


async def _end(
    session: AsyncSession,
    ctx: OrgContext,
    row: ApprovalDigest,
    status: str,
    reason: str | None,
    now: datetime,
    provider_ref: str | None = None,
) -> Sent:
    row.status = status
    row.reason = reason[:500] if reason else None
    row.provider_ref = provider_ref
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"notices.digest.{status}",
        "approval_digest",
        row.id,
        {"brand_id": str(row.brand_id), "day": row.day.isoformat(), "reason": row.reason},
    )
    return Sent(status, row.reason)


async def send(
    session: AsyncSession,
    system: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    sender: NoticeSender | None,
    digest_id: UUID,
    *,
    whatsapp: NoticeSender | None = None,
    now: datetime | None = None,
) -> Sent:
    """Sends a queued digest once (the connector worker's step).

    Checked again first, under a row lock: the person is still an active member who may
    decide approvals and see the brand, and at least one of the digest's requests still
    waits for them; otherwise it is ``skipped`` and nothing goes out. Then one execution
    token is redeemed, so a suspension or a pause since the decision still stops it, and
    the notice goes to the address the person signs in with, read here for the one call.
    Every outcome is final: a lost answer is ``unknown`` and it is never sent again.
    """
    moment = now or datetime.now(UTC)
    row = await session.get(ApprovalDigest, digest_id, with_for_update=True)
    if row is None:
        return Sent("missing")
    if row.status != "queued":
        return Sent(row.status, row.reason)
    try:
        person = await iam.context_for(session, row.organization_id, row.user_id)
    except ProblemError:
        return await _end(
            session, system, row, "skipped", "The person is no longer a member.", moment
        )
    user = await session.get(AppUser, row.user_id)
    if user is None or user.status != "active":
        return await _end(
            session, system, row, "skipped", "The person can no longer sign in.", moment
        )
    try:
        still = await waiting_for(session, person, row.brand_id, moment)
    except ProblemError:
        still = []
    listed = {str(i) for i in row.approval_ids}
    if not any(str(i.approval_id) in listed for i in still):
        return await _end(
            session, system, row, "skipped", "Nothing in it waits for the person any more.", moment
        )
    recipient = user.email
    if row.channel == "whatsapp":
        sender = whatsapp
        number = await phones.of(session, row.organization_id, row.user_id)
        if number is None:
            return await _end(
                session, system, row, "skipped", "The person removed their number.", moment
            )
        recipient = number.phone
    if sender is None:
        return await _end(
            session, system, row, "failed", "No notice sender is set up in this deployment.", moment
        )
    asked = await session.get(ActionRequest, row.action_request_id)
    if asked is None:
        return await _end(session, system, row, "failed", "Its gateway request is gone.", moment)
    try:
        token = execution.issue(tokens.key, person, asked, tokens.ttl_seconds)
        done = await worker.send_notice(
            session, person, store, tokens, token, sender, recipient=recipient
        )
    except ProblemError as problem:
        # A pause or a suspension since the decision, or a token already used.
        return await _end(session, system, row, "failed", f"Not sent: {problem.title}.", moment)
    if not done.results:
        return await _end(
            session, system, row, "failed", done.execution.error or "It was refused.", moment
        )
    result = done.results[0]
    return await _end(
        session, system, row, result.status, result.error, moment, result.provider_ref
    )
