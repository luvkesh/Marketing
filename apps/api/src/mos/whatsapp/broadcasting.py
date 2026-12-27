"""Sending a broadcast in batches (backlog 6.6.2), in the WhatsAppBroadcast workflow on the
connectors pool, as an email campaign is sent (``mos.email.sending``): each attempt sends at
most one batch, in two transactions.

The first (``claim``) locks the broadcast and:

- settles what an earlier attempt left ``sending`` (its answer was never recorded, so the
  messages may have gone): ``unknown``, never sent again;
- waits while the gateway wants an approval, and stops when it was refused or expired;
- stops when the template is no longer approved or Meta moved it to another category (its
  price with it), when the account is no longer connected, and once the last day reserved
  for sending has passed (a message sent later could be charged after the reservation);
- paces by the messaging limit read when the send was asked: the customers this number
  messaged in the last 24 hours, with any broadcast, count toward it, and while none is
  left it waits until the oldest of them is a day old;
- takes the next pending recipients, up to the connector's batch size and what the limit
  leaves, and reads their consent and the suppression list again: a contact who opted out
  (STOP, 6.6.3) or was suppressed since the send was asked is skipped, never sent;
- marks them ``sending`` under the batch's number and commits.

Before each attempt the workflow's activity reads the account's customer messages up to now
(``account_to_read``), so a STOP sent since the last sync is kept first.

The second (``send``) reads consent and the suppression list once more (a contact who
stopped between the two transactions is skipped), builds one template message per
recipient, keyed by broadcast and contact, redeems a single-use execution for the batch
(the gateway checks the decision, the approval, a suspension and pauses again; the first
batch commits the reservation) and sends it through the connector worker, the numbers
given to it for that call only. A message Meta took is ``sent``, one it refused
``failed``, one whose answer was lost ``unknown`` (never sent again; its status webhook
settles it, part 3), and one the batch never reached ``pending`` again. The broadcast is
``sent`` once no recipient is pending and at least one message went (or may have gone)
out, and ``failed`` otherwise. Once it stops, its reservation is settled to what its
messages can still cost (``mos.whatsapp.costs``).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import TemplateMessage
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance.models import ActionRequest, Approval
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.whatsapp import broadcasts, costs, statuses, templates
from mos.whatsapp.models import (
    BROADCAST_IN_FLIGHT,
    BroadcastMessage,
    WhatsAppBroadcast,
    WhatsAppTemplate,
    message_key,
)

RATE_LIMIT_FLOOR: Final = 30.0
PAUSE_POLL: Final = 300.0
WINDOW: Final = timedelta(hours=24)
NOT_REACHABLE: Final = statuses.NOT_REACHABLE


@dataclass(frozen=True)
class BroadcastAttempt:
    status: str
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


@dataclass(frozen=True)
class Claim:
    """A batch taken and committed, ready to go to the platform."""

    broadcast_id: UUID
    batch: int
    message_ids: tuple[UUID, ...]


def _final(row: WhatsAppBroadcast) -> BroadcastAttempt:
    return BroadcastAttempt(row.status, final=True)


async def _stop(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppBroadcast, reason: str
) -> BroadcastAttempt:
    skipped = await broadcasts.skip_pending(session, row, "the broadcast stopped")
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = datetime.now(UTC)
    await session.flush()
    await broadcasts.event(session, ctx, row, "whatsapp.broadcast.failed", skipped=skipped)
    await costs.settle(session, ctx, row)
    return _final(row)


async def _finish(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppBroadcast
) -> BroadcastAttempt:
    found = await broadcasts.counts(session, row.id)
    row.finished_at = datetime.now(UTC)
    if found["sent"] + found["unknown"] > 0:
        row.status = "sent"
        row.reason = None
    else:
        row.status = "failed"
        row.reason = "No message went out: every recipient was refused or skipped."
    await session.flush()
    await broadcasts.event(session, ctx, row, f"whatsapp.broadcast.{row.status}", **found)
    await costs.settle(session, ctx, row)
    return _final(row)


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    if asked.decision != "needs_approval":
        return "refused", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


def _wait(problem: ProblemError) -> float:
    detail = problem.detail if isinstance(problem.detail, dict) else {}
    return max(float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR)), 1.0)


def _template_problem(row: WhatsAppBroadcast, template: WhatsAppTemplate) -> str | None:
    if not templates.sendable(template):
        return f"The template {template.name} is {template.status} now."
    if template.category != row.category:
        return (
            f"Meta moved the template {template.name} to {template.category}, which is priced"
            " otherwise: write the broadcast again."
        )
    return None


async def _ready(
    session: AsyncSession, ctx: OrgContext, row: WhatsAppBroadcast, now: datetime
) -> tuple[ActionRequest, Approval | None, IntegrationAccount] | BroadcastAttempt:
    """The decided request, its approval and the account, or what to do instead."""
    assert row.action_request_id is not None  # noqa: S101 (sent_has_requester)
    asked = await session.get(ActionRequest, row.action_request_id)
    assert asked is not None  # noqa: S101 (FK)
    state, approval = await _approval(session, asked)
    if state == "waiting":
        return BroadcastAttempt(row.status)
    if state != "ready":
        return await _stop(session, ctx, row, f"The approval was {state}.")
    template = await session.get(WhatsAppTemplate, row.template_id)
    assert template is not None  # noqa: S101 (composite FK)
    why = _template_problem(row, template)
    if why is not None:
        return await _stop(session, ctx, row, why)
    assert row.send_until is not None  # noqa: S101 (sent_has_reservation)
    if now.astimezone(UTC).date() > row.send_until:
        return await _stop(
            session,
            ctx,
            row,
            f"The days reserved for sending it ended on {row.send_until.isoformat()}: send the"
            " rest as a new broadcast.",
        )
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        return await _stop(
            session,
            ctx,
            row,
            f"The {account.display_name} account is {account.status}: reconnect it, then send"
            " the rest as a new broadcast.",
        )
    return asked, approval, account


async def messaged(
    session: AsyncSession, account_id: UUID, now: datetime
) -> tuple[int, datetime | None]:
    """Customers the account's broadcasts messaged (or may have) in the last 24 hours, and
    when the oldest of those messages went."""
    found = (
        await session.execute(
            select(
                func.count(func.distinct(BroadcastMessage.contact_id)),
                func.min(BroadcastMessage.sent_at),
            )
            .join(WhatsAppBroadcast, WhatsAppBroadcast.id == BroadcastMessage.broadcast_id)
            .where(
                WhatsAppBroadcast.integration_account_id == account_id,
                BroadcastMessage.sent_at.is_not(None),
                BroadcastMessage.sent_at > now - WINDOW,
                BroadcastMessage.status.in_(("sent", "unknown")),
            )
        )
    ).one()
    return int(found[0] or 0), found[1]


async def _room(
    session: AsyncSession, row: WhatsAppBroadcast, now: datetime
) -> int | BroadcastAttempt:
    """How many more customers the messaging limit leaves now, or how long to wait."""
    if row.messaging_limit is None:
        return 1 << 30
    used, oldest = await messaged(session, row.integration_account_id, now)
    left = row.messaging_limit - used
    if left > 0:
        return left
    wait = (oldest + WINDOW - now).total_seconds() if oldest is not None else RATE_LIMIT_FLOOR
    return BroadcastAttempt(row.status, retry_after_seconds=max(wait, 60.0))


async def _skip_unreachable(
    session: AsyncSession,
    row: WhatsAppBroadcast,
    messages: list[BroadcastMessage],
    held: broadcasts.Held | None,
) -> list[BroadcastMessage]:
    """The messages whose contact can be reached now; the others skipped: opted out or
    suppressed, or held out while a message of theirs that may ask to stop waits for a
    person (W2-2)."""
    ids = [m.contact_id for m in messages]
    reachable = await contacts.still_reachable(session, broadcasts.CHANNEL, ids)
    waiting = await held(session, row.brand_id, ids) if held is not None else set()
    chosen: list[BroadcastMessage] = []
    for message in messages:
        if message.contact_id not in reachable:
            message.status = "skipped"
            message.batch = None
            message.skip_reason = NOT_REACHABLE
        elif message.contact_id in waiting:
            message.status = "skipped"
            message.batch = None
            message.skip_reason = broadcasts.HELD_FOR_STOP
        else:
            chosen.append(message)
    await session.flush()
    return chosen


async def _next(
    session: AsyncSession, row: WhatsAppBroadcast, size: int, held: broadcasts.Held | None
) -> list[BroadcastMessage] | None:
    """The next batch's messages, the unreachable and held ones skipped on the way; None
    when no recipient is pending."""
    while True:
        pending = list(
            await session.scalars(
                select(BroadcastMessage)
                .where(
                    BroadcastMessage.broadcast_id == row.id,
                    BroadcastMessage.status == "pending",
                )
                .order_by(BroadcastMessage.id)
                .limit(size)
                .with_for_update()
            )
        )
        if not pending:
            return None
        chosen = await _skip_unreachable(session, row, pending, held)
        if chosen:
            return chosen


async def claim(
    session: AsyncSession,
    ctx: OrgContext,
    broadcast_id: UUID,
    now: datetime | None = None,
    held: broadcasts.Held | None = None,
) -> Claim | BroadcastAttempt:
    """Take the next batch (the first transaction), or say why not now."""
    now = now or datetime.now(UTC)
    row = await session.get(WhatsAppBroadcast, broadcast_id, with_for_update=True)
    if row is None:
        return BroadcastAttempt("missing", final=True)
    if row.status not in BROADCAST_IN_FLIGHT:
        return _final(row)
    unanswered = await broadcasts.settle_unanswered(session, row)
    if unanswered:
        await broadcasts.event(
            session, ctx, row, "whatsapp.broadcast.batch_unanswered", messages=unanswered
        )
    ready = await _ready(session, ctx, row, now)
    if isinstance(ready, BroadcastAttempt):
        return ready
    _, _, account = ready
    profile = integrations.connector_for(account.platform).profile.whatsapp
    if profile is None:
        return await _stop(session, ctx, row, "The account no longer sends WhatsApp messages.")
    left = await session.scalar(
        select(BroadcastMessage.id)
        .where(BroadcastMessage.broadcast_id == row.id, BroadcastMessage.status == "pending")
        .limit(1)
    )
    if left is None:
        return await _finish(session, ctx, row)
    room = await _room(session, row, now)
    if isinstance(room, BroadcastAttempt):
        return room
    chosen = await _next(session, row, min(profile.max_batch, room), held)
    if chosen is None:
        return await _finish(session, ctx, row)
    batch = row.batches + 1
    for message in chosen:
        message.status = "sending"
        message.batch = batch
    row.batches = batch
    row.status = "sending"
    await session.flush()
    return Claim(row.id, batch, tuple(m.id for m in chosen))


async def _messages(
    session: AsyncSession, row: WhatsAppBroadcast, chosen: list[BroadcastMessage]
) -> tuple[TemplateMessage, ...]:
    phones = {
        c.id: c.phone
        for c in await session.scalars(
            select(Contact).where(Contact.id.in_([m.contact_id for m in chosen]))
        )
    }
    built: list[TemplateMessage] = []
    for message in chosen:
        phone = phones[message.contact_id]
        assert phone is not None  # noqa: S101 (reachable on WhatsApp)
        built.append(
            TemplateMessage(
                key=message_key(row.id, message.contact_id),
                to=broadcasts.digits(phone),
                template_name=row.template_name,
                language=row.language,
            )
        )
    return tuple(built)


def _unsent(chosen: list[BroadcastMessage]) -> None:
    """The batch never reached the platform: its messages wait for a later batch."""
    for message in chosen:
        message.status = "pending"
        message.batch = None


async def send(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    claimed: Claim,
    limiter: RateLimiter | None = None,
    held: broadcasts.Held | None = None,
) -> BroadcastAttempt:
    """Send a claimed batch (the second transaction)."""
    row = await session.get(WhatsAppBroadcast, claimed.broadcast_id, with_for_update=True)
    if row is None:
        return BroadcastAttempt("missing", final=True)
    chosen = list(
        await session.scalars(
            select(BroadcastMessage)
            .where(
                BroadcastMessage.id.in_(list(claimed.message_ids)),
                BroadcastMessage.status == "sending",
            )
            .order_by(BroadcastMessage.id)
            .with_for_update()
        )
    )
    if row.status not in BROADCAST_IN_FLIGHT:
        # Cancelled (or stopped) between the two transactions: nothing went.
        for message in chosen:
            message.status = "skipped"
            message.batch = None
            message.skip_reason = f"the broadcast was {row.status}"
        await session.flush()
        return _final(row)
    if not chosen:
        return BroadcastAttempt(row.status)
    ready = await _ready(session, ctx, row, datetime.now(UTC))
    if isinstance(ready, BroadcastAttempt):
        if ready.final:
            for message in chosen:
                message.status = "skipped"
                message.batch = None
                message.skip_reason = "the broadcast stopped"
        else:
            _unsent(chosen)
        await session.flush()
        return ready
    asked, approval, account = ready
    # Consent and the suppression list are read again just before the batch goes: a STOP
    # kept since the batch was claimed (a sync between the two transactions) skips its sender.
    chosen = await _skip_unreachable(session, row, chosen, held)
    if not chosen:
        return BroadcastAttempt(row.status)
    built = await _messages(session, row, chosen)
    token = execution.issue(
        tokens.key, ctx, asked, tokens.ttl_seconds, approval, batch=claimed.batch
    )
    try:
        sent = await worker.send_templates(
            session, ctx, store, tokens, token, limiter, account_id=account.id, messages=built
        )
    except ProblemError as problem:
        _unsent(chosen)
        await session.flush()
        if problem.status == 429:
            return BroadcastAttempt(row.status, retry_after_seconds=_wait(problem))
        if problem.code in ("paused", "organization_suspended"):
            reason = f"Waiting: {problem.title}."
            if row.reason != reason:
                row.reason = reason
                await session.flush()
                await broadcasts.event(session, ctx, row, "whatsapp.broadcast.held")
            return BroadcastAttempt(row.status, retry_after_seconds=PAUSE_POLL)
        return await _stop(session, ctx, row, f"The batch could not go out: {problem.title}.")

    row.reason = None
    if not sent.results:
        error = sent.execution.error or "the platform refused the batch"
        if error.startswith("rate limited"):
            _unsent(chosen)
            await session.flush()
            return BroadcastAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        if error == "credential expired":
            _unsent(chosen)
            return await _stop(
                session,
                ctx,
                row,
                f"The {account.display_name} sign-in expired: reconnect it, then send the rest"
                " as a new broadcast.",
            )
        for message in chosen:
            broadcasts.record(message, "failed", None, error)
        return await _stop(session, ctx, row, f"The platform refused a batch: {error}")
    by_key = {message_key(row.id, m.contact_id): m for m in chosen}
    tally = {"sent": 0, "failed": 0, "unknown": 0, "unsent": 0}
    for result in sent.results:
        tally[result.status] += 1
        if result.status == "unsent":
            _unsent([by_key[result.key]])
            continue
        broadcasts.record(by_key[result.key], result.status, result.provider_ref, result.error)
    await session.flush()
    await broadcasts.event(
        session, ctx, row, "whatsapp.broadcast.batch_sent", batch=claimed.batch, **tally
    )
    return BroadcastAttempt(row.status)


async def attempt(
    maker: async_sessionmaker[AsyncSession],
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    broadcast_id: UUID,
    limiter: RateLimiter | None = None,
    held: broadcasts.Held | None = None,
) -> BroadcastAttempt:
    """One attempt: claim a batch and commit, then send it. ``held`` names the contacts
    held out for now (``mos.community.whatsapp.waiting_stops``, passed by the activity)."""
    async with tenant_session(ctx, maker) as session:
        claimed = await claim(session, ctx, broadcast_id, held=held)
    if isinstance(claimed, BroadcastAttempt):
        return claimed
    async with tenant_session(ctx, maker) as session:
        return await send(session, ctx, store, tokens, claimed, limiter, held)


async def account_to_read(session: AsyncSession, broadcast_id: UUID) -> tuple[UUID, UUID] | None:
    """The brand and connected account whose customers' messages are read just before the
    broadcast's next batch, so a STOP sent since the last sync is kept (and its sender
    skipped) before anything goes; None once the broadcast stopped."""
    row = await session.get(WhatsAppBroadcast, broadcast_id)
    if row is None or row.status not in BROADCAST_IN_FLIGHT:
        return None
    account = await session.get(IntegrationAccount, row.integration_account_id)
    if account is None or account.status != "connected":
        return None
    return row.brand_id, account.id


async def gave_up(session: AsyncSession, ctx: OrgContext, broadcast_id: UUID) -> BroadcastAttempt:
    """Its workflow stopped trying after a long outage (t5-01): what went stays counted,
    messages whose answer was lost are unknown (never sent again), the rest are skipped,
    and the broadcast ends failed with a plain reason instead of staying "sending"."""
    row = await session.get(WhatsAppBroadcast, broadcast_id, with_for_update=True)
    if row is None:
        return BroadcastAttempt("missing", final=True)
    if row.status not in BROADCAST_IN_FLIGHT:
        return _final(row)
    gone = await broadcasts.settle_unanswered(session, row) > 0
    found = await broadcasts.counts(session, row.id)
    gone = gone or found["sent"] + found["unknown"] > 0
    return await _stop(session, ctx, row, worker.GAVE_UP_UNKNOWN if gone else worker.GAVE_UP)


async def check(session: AsyncSession, broadcast_id: UUID) -> BroadcastAttempt:
    """Where a broadcast stands, for the workflow's waits."""
    row = await session.get(WhatsAppBroadcast, broadcast_id)
    if row is None:
        return BroadcastAttempt("missing", final=True)
    return BroadcastAttempt(row.status, final=row.status not in BROADCAST_IN_FLIGHT)
