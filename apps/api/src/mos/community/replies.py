"""The brand's replies to comments (backlog 5.6.2, part 1).

A person writes a reply to a comment and asks for it to be sent. It goes out only as a
``community.reply`` action (``whatsapp.reply`` for a WhatsApp message) through the Action
Gateway, asked as that person with their
permissions as they are when it is sent: a pause or a policy rule stops it, a rule that
needs an approval holds it until a person approves. The reply workflow then has the
connector worker send it with a single-use execution token, and it counts as sent only once
the platform's own read returns it. Every attempt is its own gateway request
(``reply:<id>:<n>``); after an unknown outcome the next attempt reads the account first, so
one request makes at most one reply (constraint 10).

People ask for replies here (``ctx.user_id`` is required), so a comment a rule sent to a
person is never answered without one (AUTONOMY_POLICY.md section 4). A sent reply marks the
comment handled by the person who asked for it. Two agents also ask, through
``request_as_agent`` and only for a message still new: the WhatsApp sales assistant and First
Hello on comments (``mos.community.first_hello``); their replies are asked in the agent's
name and checked again before every attempt.

A WhatsApp reply (backlog 6.6.3) goes to the customer's number, which the brand's contact
holds: the engine gives it to the worker for the one call, so it is never in the request or
the audit log. It is free-form text, so it goes only inside the customer service window
(``mos.community.whatsapp.WINDOW``): asked for after the window closed it is refused
(``window_closed``), and an attempt after it closed fails. Meta's answer means it accepted
the message; delivery is reported later (status webhooks, 6.6.4).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.community import messages, whatsapp
from mos.community.models import (
    MAX_REPLY,
    MAX_REPLY_ATTEMPTS,
    REPLY_FINAL,
    CommunityComment,
    CommunityReply,
)
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.whatsapp_cloud import parse
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.core.text_length import length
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

DEPARTMENT = "community"
ACTION = "community.reply"
ACTIONS: dict[str, str] = {
    whatsapp.CHANNEL: "whatsapp.reply",
    **{channel: messages.REPLY for channel in messages.CHANNELS},
}
# Waits when the platform or our limiter says so, and between unknown outcomes.
RATE_LIMIT_FLOOR = 30.0
# The longest reply each platform takes (X counts a reply as a post, by its weighting). The
# simulated twins refuse longer ones the same way (connectors/simulated/publishing.py).
REPLY_LIMITS: dict[str, int] = {
    "instagram": 2200,
    "facebook": 8000,
    "linkedin": 1250,
    "x": 280,
    "youtube": 10000,
    "whatsapp": parse.MAX_TEXT,
    # Instagram messages: "1,000 bytes or less, encoded as UTF-8" (counted in bytes below);
    # Messenger: "less than 2000 characters" (Send API, read 2026-12-29).
    messages.INSTAGRAM_DM: 1000,
    messages.MESSENGER: 1999,
}


# Replies an agent may send for a brand on one channel in 24 hours without a person
# (AUTONOMY_POLICY.md section 5: public replies auto-limit). Past it a reply is not routine.
MAX_AGENT_REPLIES_PER_DAY = 50
BY_ASSISTANT = "Answered by the sales assistant."
# Why a WhatsApp customer may not be messaged at all (mos.contacts.service.ChannelState.why).
STOPPED = ("suppressed", "opted_out")


# The platforms' own names, for messages people read.
CHANNEL_NAMES: dict[str, str] = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "linkedin": "LinkedIn",
    "x": "X",
    "youtube": "YouTube",
    "threads": "Threads",
    "whatsapp": "WhatsApp",
    **messages.NAMES,
}


def channel_name(channel: str) -> str:
    return CHANNEL_NAMES.get(channel, channel.replace("_", " ").capitalize())


def action_for(channel: str) -> str:
    return ACTIONS.get(channel, ACTION)


def gateway_channel(channel: str) -> str:
    """The channel a reply is asked of the gateway on: the account's own (a private message
    on Instagram is an ``instagram`` action, so the account's connection and the brand's
    AI level for Instagram apply)."""
    return messages.ACCOUNT_CHANNELS.get(channel, channel)


def reply_limit(channel: str) -> int:
    return REPLY_LIMITS.get(channel, MAX_REPLY)


def reply_length(channel: str, text: str) -> int:
    if channel == messages.INSTAGRAM_DM:
        return len(text.encode())
    return length(text, "x_weighted" if channel == "x" else "characters")


@dataclass(frozen=True)
class ReplyIn:
    text: str
    idempotency_key: str


@dataclass(frozen=True)
class Requested:
    reply: CommunityReply
    created: bool


@dataclass(frozen=True)
class ReplyAttempt:
    status: str
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


def attempt_key(row: CommunityReply, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"reply:{row.id}:{attempt}"


async def _event(
    session: AsyncSession, ctx: OrgContext, row: CommunityReply, event: str, **data: object
) -> None:
    body = {
        "comment_id": str(row.comment_id),
        "status": row.status,
        "reason": row.reason,
        "attempts": row.attempts,
        **data,
    }
    await audit.record(session, ctx, event, "community_reply", row.id, body)
    await outbox.emit(session, ctx, event, "community_reply", row.id, body, brand_id=row.brand_id)


async def _by_key(session: AsyncSession, key: str) -> CommunityReply | None:
    return await session.scalar(select(CommunityReply).where(CommunityReply.idempotency_key == key))


def _replay(existing: CommunityReply, brand_id: UUID, comment_id: UUID, text: str) -> Requested:
    if (existing.brand_id, existing.comment_id, existing.text) != (brand_id, comment_id, text):
        raise ProblemError(409, "idempotency_conflict", "this key was used for a different reply")
    return Requested(existing, created=False)


async def request(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, comment_id: UUID, body: ReplyIn
) -> Requested:
    """Queue a person's reply to a comment; the reply workflow sends it. The same key with
    the same reply returns it again."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person writes and sends a reply")
    text = body.text.strip()
    existing = await _by_key(session, body.idempotency_key)
    if existing is not None:
        return _replay(existing, brand_id, comment_id, text)
    if not text:
        raise ProblemError(422, "validation_failed", "write the reply first")
    if len(text) > MAX_REPLY:
        raise ProblemError(422, "validation_failed", f"a reply has at most {MAX_REPLY} characters")
    comment = await session.get(CommunityComment, comment_id)
    if comment is None or comment.brand_id != brand_id:
        raise not_found("comment")
    limit = reply_limit(comment.channel)
    if reply_length(comment.channel, text) > limit:
        raise ProblemError(
            422,
            "reply_too_long",
            f"{channel_name(comment.channel)} takes a reply of at most {limit:,} characters",
        )
    account = await session.get(IntegrationAccount, comment.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        raise ProblemError(
            409,
            "integration_not_connected",
            f"the {account.display_name} account is {account.status}: reconnect it first",
        )
    if (
        action_for(comment.channel)
        not in integrations.connector_for(account.platform).profile.actions
    ):
        raise ProblemError(
            422, "reply_not_supported", f"{account.platform} cannot reply to comments by API"
        )
    if comment.channel == whatsapp.CHANNEL:
        await _whatsapp_ready(session, comment)
    if comment.channel in messages.CHANNELS:
        await _chat_ready(session, comment, person=True)
    row = CommunityReply(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        comment_id=comment.id,
        integration_account_id=account.id,
        channel=comment.channel,
        text=text,
        on_escalated=comment.status == "escalated" or comment.category == "escalate",
        status="queued",
        idempotency_key=body.idempotency_key,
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
        first = await _by_key(session, body.idempotency_key)
        if first is not None:
            return _replay(first, brand_id, comment_id, text)
        raise ProblemError(
            409, "idempotency_conflict", "this key is being used for another reply"
        ) from None
    from mos.community import sales_assistant  # here: it imports this module

    # A person answers the message or the comment: an agent's answer that has not gone
    # never goes, so the customer does not get two (t4-07; First Hello's too).
    await sales_assistant.stop_waiting_replies(
        session, ctx, brand_id, sales_assistant.PERSON_FIRST, comment_id=comment.id
    )
    if comment.channel in messages.CHANNELS:
        # A person answering a private chat takes it over: First Hello stays out of it,
        # and its replies there that have not gone never go, until it is handed back.
        await take_over(session, ctx, comment, on=True)
    await _event(
        session,
        ctx,
        row,
        "community.reply.requested",
        integration_account_id=str(account.id),
        on_escalated=row.on_escalated,
        # Whether the person sent the community manager's suggestion as it was.
        suggestion=(
            "none"
            if comment.suggested_reply is None
            else "unchanged"
            if comment.suggested_reply == text
            else "edited"
        ),
    )
    return Requested(row, created=True)


async def request_as_agent(
    session: AsyncSession,
    ctx: OrgContext,
    comment: CommunityComment,
    *,
    text: str,
    agent_ref: str,
    starter: UUID,
    idempotency_key: str,
    holding: bool = False,
) -> Requested:
    """Queue an agent's answer to a message or a comment, to be asked of the gateway in the
    agent's name: the WhatsApp sales assistant's (``mos.community.sales_assistant``) or First
    Hello's on a comment (``mos.community.first_hello``). The brand's autonomy level, pauses
    and policy rules decide whether it goes out, waits for a person's approval or is
    refused. ``starter`` (the person who turned the agent on) is kept as ``requested_by``.
    Never for a message a rule or an agent sent to a person, except First Hello's
    ``holding`` message in a private chat, which tells the customer a person will answer
    and leaves the message waiting for them."""
    existing = await session.scalar(
        select(CommunityReply).where(CommunityReply.idempotency_key == idempotency_key)
    )
    if existing is not None:
        return Requested(existing, created=False)
    cleaned = text.strip()
    if holding and comment.channel not in messages.CHANNELS:
        raise ProblemError(422, "not_a_chat", "a holding message goes only in a private chat")
    if comment.status not in (("new", "escalated") if holding else ("new",)):
        raise ProblemError(409, "not_new", f"the message is {comment.status}")
    if not cleaned or reply_length(comment.channel, cleaned) > reply_limit(comment.channel):
        raise ProblemError(
            422,
            "reply_too_long",
            f"the answer does not fit a {channel_name(comment.channel)} reply",
        )
    account = await session.get(IntegrationAccount, comment.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    if account.status != "connected":
        raise ProblemError(
            409, "integration_not_connected", f"the {account.display_name} account is not connected"
        )
    if comment.channel == whatsapp.CHANNEL:
        await _whatsapp_ready(session, comment)
    if comment.channel in messages.CHANNELS:
        await _chat_ready(session, comment, person=False)
    row = CommunityReply(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=comment.brand_id,
        comment_id=comment.id,
        integration_account_id=account.id,
        channel=comment.channel,
        text=cleaned,
        on_escalated=False,
        status="queued",
        idempotency_key=idempotency_key,
        attempts=0,
        data_realm=account.data_realm,
        requested_by=starter,
        requested_by_agent=agent_ref,
        holding=holding,
    )
    session.add(row)
    await session.flush()
    await _event(
        session,
        ctx,
        row,
        "community.reply.requested",
        integration_account_id=str(account.id),
        on_escalated=False,
        agent=agent_ref,
        holding=holding,
    )
    return Requested(row, created=True)


async def take_over(
    session: AsyncSession, ctx: OrgContext, comment: CommunityComment, *, on: bool
) -> None:
    """A person takes the message's chat over (``on``) or hands it back to First Hello."""
    from mos.community import first_hello  # here: it imports this module

    await messages.set_taken_over(session, ctx, comment, on=on)
    if on:
        await first_hello.stop_waiting_replies(
            session, ctx, comment.brand_id, first_hello.TAKEN_OVER, chat=comment
        )


async def routine(session: AsyncSession, row: CommunityReply, comment: CommunityComment) -> bool:
    """The routine rule for an agent's reply (AUTONOMY_POLICY.md sections 3 and 5), in code:
    the message is still new (no rule, agent or person sent it to a person), and the brand's
    agents have asked for fewer than ``MAX_AGENT_REPLIES_PER_DAY`` other replies on the
    channel in the last 24 hours that were sent or may still be. The answer itself was
    checked before the reply was made (``sales_assistant.decide`` and the output checks)."""
    if row.requested_by_agent is None:
        return False
    if comment.status not in (("new", "escalated") if row.holding else ("new",)):
        return False
    # Not routine while the customer has written again or a message of theirs waits for a
    # person (one that may ask to stop, an escalated one). A holding message is there to tell
    # a customer whose message waits for a person that one will answer: only a later
    # message stops it.
    later = CommunityComment.commented_at > comment.commented_at
    later_or_waiting = await session.scalar(
        select(CommunityComment.id)
        .where(
            CommunityComment.integration_account_id == comment.integration_account_id,
            CommunityComment.author_ref == comment.author_ref,
            CommunityComment.id != comment.id,
            later if row.holding else later | (CommunityComment.status == "escalated"),
        )
        .limit(1)
    )
    if later_or_waiting is not None:
        return False
    since = datetime.now(UTC) - timedelta(hours=24)
    others = await session.scalar(
        select(func.count())
        .select_from(CommunityReply)
        .where(
            CommunityReply.brand_id == row.brand_id,
            CommunityReply.channel == row.channel,
            CommunityReply.requested_by_agent.is_not(None),
            CommunityReply.id != row.id,
            CommunityReply.created_at >= since,
            CommunityReply.status != "failed",
        )
    )
    return (others or 0) < MAX_AGENT_REPLIES_PER_DAY


async def _recipient(session: AsyncSession, comment: CommunityComment) -> str | ProblemError:
    contact = await whatsapp.author_contact(session, comment)
    if contact is None or contact.phone is None:
        return ProblemError(
            409,
            "no_phone_number",
            "WhatsApp reaches this customer by a phone number the brand does not have: "
            "answer them in WhatsApp itself",
        )
    stopped = await _stopped(session, contact)
    if stopped is not None:
        return stopped
    return contact.phone


async def stopped(session: AsyncSession, comments: Sequence[CommunityComment]) -> dict[UUID, str]:
    """For each WhatsApp message whose customer may not be messaged: ``suppressed`` (the
    number is on the do-not-contact list) or ``opted_out`` (their newest WhatsApp consent is
    an opt-out, such as a STOP). A reply to them is refused."""
    wanted: dict[UUID, Contact] = {}
    for comment in comments:
        if comment.channel != whatsapp.CHANNEL:
            continue
        contact = await whatsapp.author_contact(session, comment)
        if contact is not None:
            wanted[comment.id] = contact
    if not wanted:
        return {}
    unique = {c.id: c for c in wanted.values()}
    states = await contacts.states(session, list(unique.values()))
    out: dict[UUID, str] = {}
    for comment_id, contact in wanted.items():
        why = states[contact.id][whatsapp.CHANNEL].why
        if why in STOPPED:
            out[comment_id] = why
    return out


async def _stopped(session: AsyncSession, contact: Contact) -> ProblemError | None:
    """Refuses any message to a customer who is on the do-not-contact list for WhatsApp or
    whose newest WhatsApp consent is an opt-out (a STOP): the brand does not message them
    again until they agree again (constraint: consent)."""
    state = (await contacts.states(session, [contact]))[contact.id][whatsapp.CHANNEL]
    if state.why == "suppressed":
        return ProblemError(
            409,
            "recipient_suppressed",
            "this number is on the do-not-contact list, so nothing is sent to it",
        )
    if state.why == "opted_out":
        return ProblemError(
            409,
            "recipient_opted_out",
            "this customer asked to stop WhatsApp messages, so nothing is sent to them "
            "until they agree again",
        )
    return None


async def _window_open(session: AsyncSession, comment: CommunityComment) -> bool:
    closes = await whatsapp.window_closes(session, comment)
    return closes is not None and datetime.now(UTC) < closes


async def _whatsapp_ready(session: AsyncSession, comment: CommunityComment) -> None:
    found = await _recipient(session, comment)
    if isinstance(found, ProblemError):
        raise found
    if not await _window_open(session, comment):
        raise ProblemError(
            409,
            "window_closed",
            "WhatsApp takes a free-form reply only within 24 hours of the customer's last "
            "message; send an approved template instead",
        )


@dataclass(frozen=True)
class ChatWindow:
    """Where an Instagram or Messenger chat stands for a reply now: inside the 24-hour
    standard window, inside a person's 7 days (``human_agent``: sent with Meta's HUMAN_AGENT
    tag), or closed for this sender (``closes_at`` None)."""

    human_agent: bool
    closes_at: datetime | None


async def chat_window(
    session: AsyncSession, comment: CommunityComment, *, person: bool
) -> ChatWindow:
    """Decided in code from the customer's newest message in the chat, never by a model:
    an agent may answer only inside 24 hours, a person inside 7 days."""
    standard = (await messages.windows(session, [comment])).get(comment.id)
    now = datetime.now(UTC)
    if standard is not None and now < standard:
        return ChatWindow(False, standard)
    if person and standard is not None:
        human = standard - messages.WINDOW + messages.HUMAN_WINDOW
        if now < human:
            return ChatWindow(True, human)
    return ChatWindow(False, None)


async def _chat_ready(session: AsyncSession, comment: CommunityComment, *, person: bool) -> None:
    if (await chat_window(session, comment, person=person)).closes_at is None:
        raise ProblemError(
            409,
            "window_closed",
            f"{channel_name(comment.channel)} takes a reply within 24 hours of the customer's "
            "last message, or a person's reply within 7 days"
            if person
            else f"{channel_name(comment.channel)} takes an automatic reply only within 24 "
            "hours of the customer's last message",
        )


async def listed(
    session: AsyncSession, brand_id: UUID, *, comment_id: UUID | None = None, limit: int = 500
) -> list[CommunityReply]:
    query = select(CommunityReply).where(CommunityReply.brand_id == brand_id)
    if comment_id is not None:
        query = query.where(CommunityReply.comment_id == comment_id)
    query = query.order_by(CommunityReply.created_at.desc(), CommunityReply.id.desc())
    return list(await session.scalars(query.limit(limit)))


async def get(session: AsyncSession, brand_id: UUID, reply_id: UUID) -> CommunityReply:
    row = await session.get(CommunityReply, reply_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("reply")
    return row


# --- sending (the reply workflow) ------------------------------------------------------------


def _final(row: CommunityReply) -> ReplyAttempt:
    return ReplyAttempt(row.status, final=True)


async def _set(
    session: AsyncSession, ctx: OrgContext, row: CommunityReply, status: str, reason: str | None
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"community.reply.{status}", external_id=row.external_id)


async def cancel(session: AsyncSession, ctx: OrgContext, row: CommunityReply, reason: str) -> None:
    """An agent's reply that has not gone yet will not go (``mos.community.sales_assistant``
    decides why); a waiting approval of it can no longer send anything."""
    if row.status in REPLY_FINAL or row.status == "unknown":
        return
    await _set(session, ctx, row, "failed", reason)


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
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
    session: AsyncSession,
    row: CommunityReply,
    comment: CommunityComment,
    account: IntegrationAccount,
) -> ActionRequest | ProblemError:
    """The newest request while it has not been executed, otherwise a new one asked as the
    person who wrote the reply, with their permissions as they are now."""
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
                session,
                row.brand_id,
                DEPARTMENT,
                gateway_channel(row.channel),
                action_for(row.channel),
            )
            if now_level >= current.autonomy_level:
                return current
            key = f"{key}:l{now_level}"
    asker = OrgContext(row.organization_id, "system", None)
    if agent is None:
        try:
            asker = await iam.context_for(session, row.organization_id, row.requested_by)
        except ProblemError:
            return ProblemError(
                409, "requester_gone", "the person who wrote it is no longer a member"
            )
    # A WhatsApp reply can go only within 24 hours of the customer's last message: its
    # approval closes then if that comes before its 48 hours (finding t3-02).
    closes = (
        await whatsapp.window_closes(session, comment) if row.channel == whatsapp.CHANNEL else None
    )
    # An Instagram or Messenger reply: its approval closes with the window it is sent in, and
    # a person's reply after 24 hours carries Meta's HUMAN_AGENT tag (decided here).
    human_agent = False
    if row.channel in messages.CHANNELS:
        window = await chat_window(session, comment, person=agent is None)
        closes, human_agent = window.closes_at, window.human_agent
    submitted = await gateway.submit(
        session,
        asker,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=action_for(row.channel),
            department=DEPARTMENT,
            idempotency_key=key,
            payload={
                "reply_id": str(row.id),
                "post_ref": comment.post_ref,
                "comment_ref": comment.platform_comment_id,
                "text": row.text,
                # Instagram takes replies on top-level comments only.
                **({"parent_ref": comment.parent_ref} if comment.parent_ref else {}),
                **({"human_agent": True} if human_agent else {}),
            },
            channel=gateway_channel(row.channel),
            target_ref={
                "comment_id": str(comment.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
                **({"send_by": closes.astimezone(UTC).isoformat()} if closes else {}),
            },
        ),
        Requester("agent", agent) if agent else gateway.user_requester(asker),
        integrations=integrations.AccountIntegrations(),
        delegations=agent_registry() if agent else None,
        routine=agent is not None and await routine(session, row, comment),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _handled(
    session: AsyncSession,
    ctx: OrgContext,
    row: CommunityReply,
    comment: CommunityComment,
    *,
    chat: bool = True,
) -> None:
    """A sent reply answers the comment: it is handled by the person who wrote it, or, for
    the sales assistant's answer, by no person, with a note saying so. In an Instagram or
    Messenger chat it answers the customer's earlier messages waiting with it too."""
    if chat:
        for waiting_too in await messages.earlier(session, comment):
            await _handled(session, ctx, row, waiting_too, chat=False)
    if comment.status not in ("new", "escalated"):
        return
    before = comment.status
    comment.status = "handled"
    if row.requested_by_agent is None:
        comment.decided_by = row.requested_by
    else:
        comment.note = BY_ASSISTANT
    comment.decided_at = datetime.now(UTC)
    await session.flush()
    data = {"before": {"status": before}, "status": "handled", "reply_id": str(row.id)}
    if row.requested_by_agent is not None:
        data["agent"] = row.requested_by_agent
    await audit.record(
        session, ctx, "community.comment.decided", "community_comment", comment.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "community.comment.decided",
        "community_comment",
        comment.id,
        data,
        brand_id=comment.brand_id,
    )


async def account_to_read(session: AsyncSession, reply_id: UUID) -> tuple[UUID, UUID] | None:
    """The brand and connected account whose customers' messages are read just before a
    WhatsApp reply's attempt, so a STOP sent since the last sync is kept (and the reply
    refused) before anything goes. None for other channels, a reply that is done, or one
    still waiting for a person's approval (it is read once the approval is decided)."""
    row = await session.get(CommunityReply, reply_id)
    if row is None or row.channel != whatsapp.CHANNEL or row.status in REPLY_FINAL:
        return None
    if row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS:
        return None
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        if asked is not None and (await _approval(session, asked))[0] == "waiting":
            return None
    account = await session.get(IntegrationAccount, row.integration_account_id)
    if account is None or account.status != "connected":
        return None
    return row.brand_id, account.id


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    reply_id: UUID,
    limiter: RateLimiter | None = None,
    *,
    steps: bool = False,
) -> ReplyAttempt:
    """One attempt to send a reply. With ``steps`` (a ``stepped_session``, as the worker
    runs it) the send is committed as begun before the platform is called, so a worker
    that dies mid-send is never taken for one that never tried (t5-02)."""
    row = await session.get(CommunityReply, reply_id, with_for_update=True)
    if row is None:
        return ReplyAttempt("missing", final=True)
    if row.status in REPLY_FINAL:
        return _final(row)
    if row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS:
        return _final(row)
    comment = await session.get(CommunityComment, row.comment_id)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert comment is not None  # noqa: S101 (composite FK)
    assert account is not None  # noqa: S101 (composite FK)

    # The sales assistant's answer is checked again right before it is asked of the gateway
    # or sent, and while it waits for an approval: a person who answered first, a newer
    # message, a turned-off assistant, a changed product or a lower level stop it. Not after
    # an unknown outcome: the last attempt may have sent it, and the worker reads first.
    if row.requested_by_agent is not None and row.status != "unknown":
        # here: they import this module
        from mos.community import first_hello, sales_assistant

        if first_hello.is_ours(row.requested_by_agent):
            stale = await first_hello.recheck(session, ctx, row)
        else:
            stale = await sales_assistant.recheck(session, ctx, row)
        if stale is not None:
            await _set(session, ctx, row, "failed", stale)
            return _final(row)

    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return ReplyAttempt(row.status)
        if state != "ready":
            await _set(
                session,
                ctx,
                row,
                "failed",
                approvals.closed_text(asked, await approvals.for_request(session, asked.id)),
            )
            return _final(row)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then "
            "send the reply again.",
        )
        return _final(row)

    reconcile = row.status == "unknown"
    recipient = None
    if row.channel == whatsapp.CHANNEL:
        found = await _recipient(session, comment)
        if isinstance(found, ProblemError):
            await _set(session, ctx, row, "failed", f"{found.title[:1].upper()}{found.title[1:]}.")
            return _final(row)
        # After an unknown outcome the worker first looks for the message the last attempt
        # may have sent, whatever the time; a new one past the window Meta would refuse.
        if not reconcile and not await _window_open(session, comment):
            await _set(
                session,
                ctx,
                row,
                "failed",
                "The 24-hour window closed before it was sent: WhatsApp takes only an "
                "approved template now.",
            )
            return _final(row)
        recipient = found
    if row.channel in messages.CHANNELS:
        # Meta's id for the customer (PSID or IGSID), given to the worker for the one call.
        window = await chat_window(session, comment, person=row.requested_by_agent is None)
        if not reconcile and window.closes_at is None:
            await _set(
                session,
                ctx,
                row,
                "failed",
                "The 24-hour window closed before it was sent, so an automatic reply cannot go."
                if row.requested_by_agent is not None
                else "The 7 days Meta allows for a person's reply passed before it was sent.",
            )
            return _final(row)
        recipient = comment.author_ref
    asked_now = await _gateway_request(session, row, comment, account)
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return _final(row)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return _final(row)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return ReplyAttempt(row.status)
    if state != "ready":
        await _set(
            session,
            ctx,
            row,
            "failed",
            approvals.closed_text(asked_now, await approvals.for_request(session, asked_now.id)),
        )
        return _final(row)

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
            reconcile=reconcile,
            recipient=recipient,
            steps=steps,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return ReplyAttempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return _final(row)

    executed = done.execution
    row.attempts += 1
    if done.unchecked:
        # Never sent again by itself: a person checks the account first.
        row.attempts = max(row.attempts, MAX_REPLY_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.UNCHECKED)
        return _final(row)
    if executed.status == "succeeded" and executed.verified:
        row.external_id = executed.platform_ref
        row.url = done.url
        row.verified_at = datetime.now(UTC)
        await _set(session, ctx, row, "sent", None)
        if not row.holding:
            await _handled(session, ctx, row, comment)
        return _final(row)
    if executed.status == "failed":
        error = executed.error or "the platform refused it"
        if error == "credential expired":
            await _set(
                session,
                ctx,
                row,
                "failed",
                f"The {account.display_name} sign-in expired: reconnect it, then send the "
                "reply again.",
            )
            return _final(row)
        if error.startswith("rate limited"):
            await session.flush()
            return ReplyAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        await _set(session, ctx, row, "failed", f"The platform refused it: {error}")
        return _final(row)
    reason = (
        "Sent, but the platform's read did not return the reply."
        if executed.status == "succeeded"
        else f"Outcome unknown: {executed.error or 'no answer'}."
    )
    if row.attempts >= MAX_REPLY_ATTEMPTS:
        await _set(
            session,
            ctx,
            row,
            "unknown",
            f"{reason} Stopped after {MAX_REPLY_ATTEMPTS} attempts: check the account before "
            "sending again.",
        )
        return _final(row)
    await _set(session, ctx, row, "unknown", reason)
    return ReplyAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)


async def gave_up(session: AsyncSession, ctx: OrgContext, reply_id: UUID) -> ReplyAttempt:
    """Its workflow stopped trying after a long outage (t5-01): the reply ends, held as
    unknown when it may have gone, else failed, so it is never left "in progress"."""
    row = await session.get(CommunityReply, reply_id, with_for_update=True)
    if row is None:
        return ReplyAttempt("missing", final=True)
    if row.status in REPLY_FINAL or (
        row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS
    ):
        return _final(row)
    if await worker.may_have_gone(session, row.action_request_id):
        row.attempts = max(row.attempts, MAX_REPLY_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.GAVE_UP_UNKNOWN)
    else:
        await _set(session, ctx, row, "failed", worker.GAVE_UP)
    return _final(row)


# What the approval of a reply says about it (W2-3) ------------------------------------------


@dataclass(frozen=True)
class Unsent:
    """A reply whose approved request was never carried out: it failed before it went."""

    at: datetime
    reason: str


async def unsent(session: AsyncSession, request_ids: Sequence[UUID]) -> dict[UUID, Unsent]:
    """For approved requests with no execution: the replies that failed before they went
    (the customer opted out, the window closed, the account was disconnected), so the
    approval says it did not go instead of "not yet"."""
    if not request_ids:
        return {}
    used = select(ActionExecution.action_request_id).where(
        ActionExecution.action_request_id.in_(list(request_ids))
    )
    rows = await session.scalars(
        select(CommunityReply).where(
            CommunityReply.action_request_id.in_(list(request_ids)),
            CommunityReply.status == "failed",
            CommunityReply.action_request_id.not_in(used),
        )
    )
    out: dict[UUID, Unsent] = {}
    for row in rows:
        assert row.action_request_id is not None  # noqa: S101 (filtered)
        out[row.action_request_id] = Unsent(row.updated_at, row.reason or "it was not sent")
    return out


STOPPED_WARNING: dict[str, str] = {
    "suppressed": "This number is on your do-not-contact list now, so this reply cannot be"
    " sent even if you approve it.",
    "opted_out": "This customer has since asked to stop WhatsApp messages, so this reply"
    " cannot be sent even if you approve it.",
}


async def stopped_requests(session: AsyncSession, request_ids: Sequence[UUID]) -> dict[UUID, str]:
    """For waiting WhatsApp reply requests: a warning when the customer may no longer be
    messaged (suppressed or opted out since it was asked), so the approval says so before
    anyone approves it."""
    if not request_ids:
        return {}
    rows = list(
        await session.scalars(
            select(CommunityReply).where(
                CommunityReply.action_request_id.in_(list(request_ids)),
                CommunityReply.channel == whatsapp.CHANNEL,
                CommunityReply.status.not_in(REPLY_FINAL),
            )
        )
    )
    if not rows:
        return {}
    comments = {
        c.id: c
        for c in await session.scalars(
            select(CommunityComment).where(CommunityComment.id.in_([r.comment_id for r in rows]))
        )
    }
    found = await stopped(session, list(comments.values()))
    out: dict[UUID, str] = {}
    for row in rows:
        why = found.get(row.comment_id)
        if why is not None and row.action_request_id is not None:
            out[row.action_request_id] = STOPPED_WARNING[why]
    return out


async def check(session: AsyncSession, reply_id: UUID) -> ReplyAttempt:
    """Where a reply stands, for the workflow's waits."""
    row = await session.get(CommunityReply, reply_id)
    if row is None:
        return ReplyAttempt("missing", final=True)
    final = row.status in REPLY_FINAL or (
        row.status == "unknown" and row.attempts >= MAX_REPLY_ATTEMPTS
    )
    return ReplyAttempt(row.status, final=final)
