"""The brand's replies to reviews (growth backlog G.2.4).

A person writes a reply (or edits a suggested one) and asks for it to be sent. It goes out
only as a ``community.review_reply`` action through the Action Gateway, asked as that person with
their permissions when it is sent: a pause or a policy rule stops it, a rule that needs an
approval holds it. The reply workflow has the connector worker send it with a single-use
execution token, and it counts as sent only once the platform's read returns it. Each
attempt is its own gateway request (``review-reply:<id>:<n>``), so one request makes at
most one reply (constraint 10).

A reply is routine (AUTONOMY_POLICY.md) only for 4 or 5 stars with no complaint and nothing
urgent; a complaint's reply never is. Google Play takes at most 350 characters.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.plans import features
from mos.reputation.models import (
    MAX_REPLY,
    MAX_REPLY_ATTEMPTS,
    REPLY_FINAL,
    Review,
    ReviewReply,
)
from mos.reputation.service import routine

ACTION = "community.review_reply"
DEPARTMENT = "community"
RATE_LIMIT_FLOOR = 30.0
# The longest reply per channel where the platform's docs state it.
REPLY_LIMITS: dict[str, int] = {"google_play": 350}
# The platforms' own names, for messages people read.
CHANNEL_NAMES: dict[str, str] = {
    "google_play": "Google Play",
    "google_business": "Google",
    "app_store": "The App Store",
}


@dataclass(frozen=True)
class Requested:
    reply: ReviewReply
    created: bool


@dataclass(frozen=True)
class Attempt:
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def limit(channel: str) -> int:
    return REPLY_LIMITS.get(channel, MAX_REPLY)


def attempt_key(row: ReviewReply, n: int) -> str:
    return f"review-reply:{row.id}:{n}"


async def _event(session: AsyncSession, ctx: OrgContext, row: ReviewReply, event: str) -> None:
    body = {
        "review_id": str(row.review_id),
        "status": row.status,
        "attempts": row.attempts,
        "routine": row.routine,
        "reason": row.reason,
    }
    await audit.record(session, ctx, event, "review_reply", row.id, body)
    await outbox.emit(session, ctx, event, "review_reply", row.id, body, brand_id=row.brand_id)


async def _by_key(session: AsyncSession, key: str) -> ReviewReply | None:
    return await session.scalar(select(ReviewReply).where(ReviewReply.idempotency_key == key))


def _replay(existing: ReviewReply, brand_id: UUID, review_id: UUID, text: str) -> Requested:
    if (existing.brand_id, existing.review_id, existing.text) != (brand_id, review_id, text):
        raise ProblemError(409, "idempotency_conflict", "this key was used for another reply")
    return Requested(existing, created=False)


async def request(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    review_id: UUID,
    text: str,
    idempotency_key: str,
) -> Requested:
    await features.require(session, ctx.org_id, "insights")
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person writes and sends a reply")
    text = text.strip()
    existing = await _by_key(session, idempotency_key)
    if existing is not None:
        return _replay(existing, brand_id, review_id, text)
    if not text:
        raise ProblemError(422, "validation_failed", "write the reply first")
    review = await session.get(Review, review_id)
    if review is None or review.brand_id != brand_id:
        raise not_found("review")
    most = limit(review.channel)
    if len(text) > most:
        raise ProblemError(
            422,
            "reply_too_long",
            f"{CHANNEL_NAMES.get(review.channel, review.channel.replace('_', ' ').capitalize())} "
            f"takes a reply of at most {most:,} characters",
        )
    waiting = await session.scalar(
        select(ReviewReply.id).where(
            ReviewReply.review_id == review.id, ReviewReply.status.not_in(REPLY_FINAL)
        )
    )
    if waiting is not None:
        raise ProblemError(409, "reply_in_progress", "a reply to this review is on its way")
    account = await session.get(IntegrationAccount, review.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}: reconnect it first",
        )
    if ACTION not in integrations.connector_for(account.platform).profile.actions:
        raise ProblemError(422, "reply_not_supported", f"{account.platform} cannot reply by API")
    row = ReviewReply(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        review_id=review.id,
        integration_account_id=account.id,
        channel=review.channel,
        text=text,
        routine=routine(review),
        status="queued",
        idempotency_key=idempotency_key,
        attempts=0,
        data_realm=account.data_realm,
        requested_by=ctx.user_id,
    )
    try:
        # Added inside the savepoint, so a clash leaves the transaction usable.
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        # Two presses that crossed: the other one saved first, and is this reply.
        first = await _by_key(session, idempotency_key)
        if first is not None:
            return _replay(first, brand_id, review_id, text)
        raise ProblemError(409, "idempotency_conflict", "this key is in use") from None
    await _event(session, ctx, row, "reviews.reply.requested")
    return Requested(row, created=True)


async def listed(
    session: AsyncSession, brand_id: UUID, review_id: UUID | None = None, limit_rows: int = 200
) -> list[ReviewReply]:
    q = select(ReviewReply).where(ReviewReply.brand_id == brand_id)
    if review_id is not None:
        q = q.where(ReviewReply.review_id == review_id)
    return list(
        await session.scalars(
            q.order_by(ReviewReply.created_at.desc(), ReviewReply.id.desc()).limit(limit_rows)
        )
    )


async def get(session: AsyncSession, brand_id: UUID, reply_id: UUID) -> ReviewReply:
    row = await session.get(ReviewReply, reply_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("review reply")
    return row


# --- sending (the review reply workflow) -----------------------------------------------------


async def _set(
    session: AsyncSession, ctx: OrgContext, row: ReviewReply, status: str, reason: str | None
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"reviews.reply.{status}")


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


async def _gateway_request(
    session: AsyncSession, row: ReviewReply, review: Review, account: IntegrationAccount
) -> ActionRequest | ProblemError:
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        return ProblemError(409, "requester_gone", "the person who wrote it is no longer a member")
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload={
                "reply_id": str(row.id),
                "review_ref": review.platform_review_id,
                "rating": review.rating,
                "flags": list(review.flags),
                "text": row.text,
            },
            channel=row.channel,
            target_ref={
                "review_id": str(review.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        routine=row.routine,
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _replied(
    session: AsyncSession, ctx: OrgContext, row: ReviewReply, review: Review
) -> None:
    review.reply_text = row.text
    review.replied_at = row.verified_at
    review.status = "replied"
    review.flags = [f for f in review.flags if f != "needs_reply"]
    review.decided_by = row.requested_by
    review.decided_at = datetime.now(UTC)
    await session.flush()


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    reply_id: UUID,
    limiter: RateLimiter | None = None,
    *,
    steps: bool = False,
) -> Attempt:
    """One attempt to send it. With ``steps`` (a ``stepped_session``, as the worker runs
    it) the send is committed as begun before the platform is called, so a worker that
    dies mid-send is never taken for one that never tried (t5-02)."""
    row = await session.get(ReviewReply, reply_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in REPLY_FINAL or (
        row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS
    ):
        return Attempt(row.status, final=True)
    review = await session.get(Review, row.review_id)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert review is not None  # noqa: S101 (composite FK)
    assert account is not None  # noqa: S101 (composite FK)
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return Attempt(row.status)
        if state != "ready":
            await _set(
                session,
                ctx,
                row,
                "failed",
                approvals.closed_text(asked, await approvals.for_request(session, asked.id)),
            )
            return Attempt(row.status, final=True)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then send "
            "the reply again.",
        )
        return Attempt(row.status, final=True)
    asked_now = await _gateway_request(session, row, review, account)
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return Attempt(row.status, final=True)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return Attempt(row.status, final=True)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return Attempt(row.status)
    if state != "ready":
        await _set(
            session,
            ctx,
            row,
            "failed",
            approvals.closed_text(asked_now, await approvals.for_request(session, asked_now.id)),
        )
        return Attempt(row.status, final=True)
    token = execution.issue(tokens.key, ctx, asked_now, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            reconcile=row.status == "unknown",
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return Attempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return Attempt(row.status, final=True)
    executed = done.execution
    row.attempts += 1
    if done.unchecked:
        # Never sent again by itself: a person checks the account first.
        row.attempts = max(row.attempts, MAX_REPLY_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.UNCHECKED)
        return Attempt(row.status, final=True)
    if executed.status == "succeeded" and executed.verified:
        row.external_id = executed.platform_ref
        row.verified_at = datetime.now(UTC)
        await _set(session, ctx, row, "sent", None)
        await _replied(session, ctx, row, review)
        return Attempt(row.status, final=True)
    if executed.status == "failed":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The platform refused it: {executed.error or 'no reason given'}",
        )
        return Attempt(row.status, final=True)
    reason = (
        "Sent, but the platform's read did not return the reply."
        if executed.status == "succeeded"
        else f"Outcome unknown: {executed.error or 'no answer'}."
    )
    await _set(session, ctx, row, "unknown", reason)
    final = row.attempts >= MAX_REPLY_ATTEMPTS
    return Attempt(row.status, None if final else RATE_LIMIT_FLOOR, final)


async def gave_up(session: AsyncSession, ctx: OrgContext, reply_id: UUID) -> Attempt:
    """Its workflow stopped trying after a long outage (t5-01): the reply ends, held as
    unknown when it may have gone, else failed, so it is never left "in progress"."""
    row = await session.get(ReviewReply, reply_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in REPLY_FINAL or (
        row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS
    ):
        return Attempt(row.status, final=True)
    if await worker.may_have_gone(session, row.action_request_id):
        row.attempts = max(row.attempts, MAX_REPLY_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.GAVE_UP_UNKNOWN)
    else:
        await _set(session, ctx, row, "failed", worker.GAVE_UP)
    return Attempt(row.status, final=True)


async def check(session: AsyncSession, reply_id: UUID) -> Attempt:
    row = await session.get(ReviewReply, reply_id)
    if row is None:
        return Attempt("missing", final=True)
    final = row.status in REPLY_FINAL or (
        row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS
    )
    return Attempt(row.status, final=final)
