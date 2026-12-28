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

First Hello (``mos.reputation.first_hello``) asks for a reply in the community manager's
name (``request_as_agent``): it is asked of the gateway as the agent, with the agent's
delegation, and is routine only within ``MAX_AGENT_REPLIES_PER_DAY`` agent replies a day on
the channel. It is checked again before every attempt, and a person's own reply to the
review stops it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.gateway import Requester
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
# Replies an agent may send for a brand on one channel in 24 hours without a person
# (AUTONOMY_POLICY.md section 5: public replies auto-limit). Past it a reply is not routine.
MAX_AGENT_REPLIES_PER_DAY = 50
PERSON_FIRST = "A person answered the review first."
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


def channel_name(channel: str) -> str:
    return CHANNEL_NAMES.get(channel, channel.replace("_", " ").capitalize())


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
            f"{channel_name(review.channel)} takes a reply of at most {most:,} characters",
        )
    # A person's reply wins over First Hello's that has not gone yet.
    await stop_agent_replies(session, ctx, review.id, PERSON_FIRST)
    await _not_waiting(session, review)
    account = await _account(session, review)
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


async def _not_waiting(session: AsyncSession, review: Review) -> None:
    waiting = await session.scalar(
        select(ReviewReply.id).where(
            ReviewReply.review_id == review.id, ReviewReply.status.not_in(REPLY_FINAL)
        )
    )
    if waiting is not None:
        raise ProblemError(409, "reply_in_progress", "a reply to this review is on its way")


async def _account(session: AsyncSession, review: Review) -> IntegrationAccount:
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
    return account


async def request_as_agent(
    session: AsyncSession,
    ctx: OrgContext,
    review: Review,
    *,
    text: str,
    agent_ref: str,
    starter: UUID,
    idempotency_key: str,
) -> Requested:
    """Queue First Hello's reply to a review, to be asked of the gateway in the agent's name
    (``mos.reputation.first_hello``): the brand's autonomy level, pauses, policy rules and
    approvals decide whether it goes out. ``starter`` (the person who turned First Hello on)
    is kept as ``requested_by``. Only for a review still waiting for its first reply."""
    existing = await _by_key(session, idempotency_key)
    if existing is not None:
        return Requested(existing, created=False)
    cleaned = text.strip()
    if review.status != "new" or review.reply_text:
        raise ProblemError(409, "not_new", "the review has a reply or was set aside")
    if not cleaned or len(cleaned) > limit(review.channel):
        raise ProblemError(
            422, "reply_too_long", f"the answer does not fit a {channel_name(review.channel)} reply"
        )
    await _not_waiting(session, review)
    account = await _account(session, review)
    row = ReviewReply(
        id=uuid7(),
        organization_id=review.organization_id,
        brand_id=review.brand_id,
        review_id=review.id,
        integration_account_id=account.id,
        channel=review.channel,
        text=cleaned,
        routine=routine(review),
        status="queued",
        idempotency_key=idempotency_key,
        attempts=0,
        data_realm=account.data_realm,
        requested_by=starter,
        requested_by_agent=agent_ref,
    )
    session.add(row)
    await session.flush()
    await _event(session, ctx, row, "reviews.reply.requested")
    return Requested(row, created=True)


async def stop_agent_replies(
    session: AsyncSession,
    ctx: OrgContext,
    review_id: UUID | None,
    reason: str,
    *,
    brand_id: UUID | None = None,
) -> list[ReviewReply]:
    """Fails the agents' replies that have not gone yet (queued or waiting for an approval),
    on one review or (``brand_id``) all the brand's; a waiting approval of one can no longer
    send anything. Never one whose outcome is unknown: it may have gone."""
    query = select(ReviewReply).where(
        ReviewReply.requested_by_agent.is_not(None),
        ReviewReply.status.in_(("queued", "awaiting_approval")),
    )
    if review_id is not None:
        query = query.where(ReviewReply.review_id == review_id)
    if brand_id is not None:
        query = query.where(ReviewReply.brand_id == brand_id)
    rows = list(
        await session.scalars(
            query.with_for_update().execution_options(populate_existing=True)
        )
    )
    for row in rows:
        await _set(session, ctx, row, "failed", reason)
    if rows:
        from mos.reputation import first_hello  # here: it imports this module

        for row in rows:
            await first_hello.reply_stopped(session, ctx, row.id, reason)
    return rows


async def agent_routine(session: AsyncSession, row: ReviewReply, review: Review) -> bool:
    """The routine rule for an agent's reply, in code: the review is still routine (4 or 5
    stars, no complaint, nothing urgent) and the brand's agents asked for fewer than
    ``MAX_AGENT_REPLIES_PER_DAY`` other replies on the channel in the last 24 hours that were
    sent or may still be."""
    if row.requested_by_agent is None or not routine(review):
        return False
    since = datetime.now(UTC) - timedelta(hours=24)
    others = await session.scalar(
        select(func.count())
        .select_from(ReviewReply)
        .where(
            ReviewReply.brand_id == row.brand_id,
            ReviewReply.channel == row.channel,
            ReviewReply.requested_by_agent.is_not(None),
            ReviewReply.id != row.id,
            ReviewReply.created_at >= since,
            ReviewReply.status != "failed",
        )
    )
    return (others or 0) < MAX_AGENT_REPLIES_PER_DAY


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
    agent = row.requested_by_agent
    key = attempt_key(row, row.attempts + 1)
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            if agent is None or current.autonomy_level is None:
                return current
            # An agent's request decided at a higher level than the brand has now is asked
            # again (AUTONOMY_POLICY.md: a lower level stops it like any request).
            now_level = await gateway.resolve_autonomy(
                session, row.brand_id, DEPARTMENT, row.channel, ACTION
            )
            if now_level >= current.autonomy_level:
                return current
            key = f"{key}:l{now_level}"
    person = OrgContext(row.organization_id, "system", None)
    if agent is None:
        try:
            person = await iam.context_for(session, row.organization_id, row.requested_by)
        except ProblemError:
            return ProblemError(
                409, "requester_gone", "the person who wrote it is no longer a member"
            )
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=key,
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
        Requester("agent", agent) if agent else gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        delegations=agent_registry() if agent else None,
        routine=await agent_routine(session, row, review) if agent else row.routine,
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
    # An agent's reply was decided by no person.
    review.decided_by = row.requested_by if row.requested_by_agent is None else None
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
    # First Hello's reply is checked again right before it is asked of the gateway or sent,
    # and while it waits for an approval. Not after an unknown outcome: it may have gone.
    if row.requested_by_agent is not None and row.status != "unknown":
        from mos.reputation import first_hello  # here: it imports this module

        stale = await first_hello.recheck(session, ctx, row, review)
        if stale is not None:
            await _set(session, ctx, row, "failed", stale)
            return Attempt(row.status, final=True)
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
