"""Private messages on Instagram and Facebook Messenger (First Hello part 4), kept as
``community_comment`` rows on their own channels, one conversation per ``post_ref``
(agreed with Lead Hunter, ``mos.leads.hunter.CHAT_CHANNELS``). They are personal data: kept
per brand, never written to logs or audit data, and a message the customer unsends is
deleted from our copy at once."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import and_, exists, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from mos.audit import service as audit
from mos.community.assistant_models import SalesAssistantAnswer
from mos.community.models import CommunityChat, CommunityComment, CommunityReply
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.iam.models import AppUser
from mos.integrations.models import IntegrationAccount

INSTAGRAM_DM: Final = "instagram_dm"
MESSENGER: Final = "messenger"
CHANNELS: Final = (INSTAGRAM_DM, MESSENGER)
# A reply to a private message, sent with Meta's Send API through the gateway
# (``mos.community.replies``): inside the 24-hour window, or by a person within 7 days.
REPLY: Final = "community.message_reply"
UNSENT: Final = "The customer unsent this message, so its words were deleted."
# The most lines one chat shows.
MAX_CHAT: Final = 500
# The community manager First Hello answers as (``d9.community_manager@<n>``).
FIRST_HELLO: Final = "d9.community_manager@"
# The account a chat belongs to: its replies are that channel's actions at the gateway.
ACCOUNT_CHANNELS: Final = {INSTAGRAM_DM: "instagram", MESSENGER: "facebook"}
NAMES: Final = {INSTAGRAM_DM: "Instagram messages", MESSENGER: "Messenger"}


async def forget_unsent(
    session: AsyncSession, ctx: OrgContext, account_id: UUID, refs: Sequence[str]
) -> int:
    """Deletes the words of messages their sender unsent (Instagram's ``is_deleted``), and
    takes them off every queue. The row stays, empty, so the chat shows a message was
    unsent and a read of it again changes nothing."""
    if not refs:
        return 0
    now = datetime.now(UTC)
    gone = list(
        await session.scalars(
            update(CommunityComment)
            .where(
                CommunityComment.integration_account_id == account_id,
                CommunityComment.channel.in_(CHANNELS),
                CommunityComment.platform_comment_id.in_(list(refs)),
                CommunityComment.note.is_distinct_from(UNSENT),
            )
            .values(
                text="",
                status="dismissed",
                note=UNSENT,
                decided_at=now,
                decided_by=None,
                suggested_reply=None,
                suggestion_note=None,
            )
            .returning(CommunityComment.id)
        )
    )
    for comment_id in gone:
        await audit.record(
            session, ctx, "community.message_unsent", "community_comment", comment_id, {}
        )
    return len(gone)


# --- Inbox: which channels are private, the 24-hour window, one chat ------------------------

# Private messages of every kind: WhatsApp's too (mos.community.whatsapp).
PRIVATE_CHANNELS: Final = ("whatsapp", INSTAGRAM_DM, MESSENGER)
# The Instagram / Facebook filter: comments and private messages of each.
PLATFORM_CHANNELS: Final = {
    "instagram": ("instagram", INSTAGRAM_DM),
    "facebook": ("facebook", MESSENGER),
}
# Meta's standard messaging window: "24 hours to respond to a user" after their message.
WINDOW: Final = timedelta(hours=24)
# A person's reply after it goes with the HUMAN_AGENT tag, "within 7 days of the person's
# message" (Send API reference, read 2026-12-29). An agent's reply never does.
HUMAN_WINDOW: Final = timedelta(days=7)


async def windows(
    session: AsyncSession, comments: Iterable[CommunityComment]
) -> dict[UUID, datetime]:
    """When each Instagram or Messenger message's 24-hour window closes: 24 hours after the
    customer's newest message in the same chat."""
    wanted = [c for c in comments if c.channel in CHANNELS]
    if not wanted:
        return {}
    keys = sorted({(c.integration_account_id, c.post_ref) for c in wanted})
    newest = {
        (account_id, chat): at
        for account_id, chat, at in await session.execute(
            select(
                CommunityComment.integration_account_id,
                CommunityComment.post_ref,
                func.max(CommunityComment.commented_at),
            )
            .where(
                CommunityComment.channel.in_(CHANNELS),
                tuple_(CommunityComment.integration_account_id, CommunityComment.post_ref).in_(
                    keys
                ),
            )
            .group_by(CommunityComment.integration_account_id, CommunityComment.post_ref)
        )
    }
    return {
        c.id: newest[(c.integration_account_id, c.post_ref)] + WINDOW
        for c in wanted
        if (c.integration_account_id, c.post_ref) in newest
    }


@dataclass(frozen=True)
class ChatLine:
    """One line of a chat: the customer's message, or the brand's reply and who sent it."""

    id: UUID
    side: Literal["customer", "brand"]
    who: str
    sent_by: Literal["customer", "person", "first_hello", "assistant"]
    text: str
    at: datetime
    status: str
    unsent: bool = False
    holding: bool = False


@dataclass(frozen=True)
class Chat:
    channel: str
    account_name: str
    author: str
    data_realm: str
    window_closes_at: datetime | None
    lines: list[ChatLine]
    taken_over_by: str | None = None
    taken_over_at: datetime | None = None


async def chat(session: AsyncSession, brand_id: UUID, comment_id: UUID) -> Chat:
    """The whole private chat one message is in, oldest first: the customer's messages and
    the brand's replies, each with who sent it (a teammate by name, First Hello, or the
    sales assistant). WhatsApp chats are one per customer and number; Instagram and
    Messenger chats are Meta's conversation."""
    found = await session.get(CommunityComment, comment_id)
    if found is None or found.brand_id != brand_id or found.channel not in PRIVATE_CHANNELS:
        raise not_found("private message")
    account = await session.get(IntegrationAccount, found.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    rows = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.brand_id == brand_id,
                CommunityComment.integration_account_id == found.integration_account_id,
                CommunityComment.channel == found.channel,
                CommunityComment.post_ref == found.post_ref,
            )
            .order_by(CommunityComment.commented_at, CommunityComment.id)
            .limit(MAX_CHAT)
        )
    )
    lines = [
        ChatLine(
            c.id,
            "customer",
            c.author_name or "Customer",
            "customer",
            c.text,
            c.commented_at,
            c.status,
            unsent=c.note == UNSENT,
        )
        for c in rows
    ]
    sent = list(
        await session.execute(
            select(CommunityReply, AppUser.name)
            .join(AppUser, AppUser.id == CommunityReply.requested_by)
            .where(
                CommunityReply.brand_id == brand_id,
                CommunityReply.comment_id.in_([c.id for c in rows]),
            )
        )
    )
    for reply, name in sent:
        agent = reply.requested_by_agent or ""
        by: Literal["person", "first_hello", "assistant"] = (
            "person"
            if not agent
            else "first_hello"
            if agent.startswith(FIRST_HELLO)
            else "assistant"
        )
        who = {
            "person": name or "A teammate",
            "first_hello": "First Hello (AI)",
            "assistant": "Sales assistant (AI)",
        }[by]
        lines.append(
            ChatLine(
                reply.id,
                "brand",
                who,
                by,
                reply.text,
                reply.verified_at or reply.created_at,
                reply.status,
                holding=reply.holding,
            )
        )
    lines.sort(key=lambda line: (line.at, str(line.id)))
    closes = (await windows(session, [found])).get(found.id) if found.channel in CHANNELS else None
    held = await _chat_row(session, found) if found.channel in CHANNELS else None
    holder = (
        await session.get(AppUser, held.taken_over_by)
        if held is not None and held.taken_over_by is not None
        else None
    )
    return Chat(
        found.channel,
        account.display_name,
        found.author_name,
        found.data_realm,
        closes,
        lines,
        taken_over_by=(holder.name or "A teammate") if holder is not None else None,
        taken_over_at=held.taken_over_at if held is not None else None,
    )


# --- First Hello on private messages ---------------------------------------------------------

# The customer's earlier messages a reply also answers (since the brand last answered).
MAX_EARLIER: Final = 10


async def waiting(
    session: AsyncSession, brand_id: UUID, channels: Sequence[str], *, limit: int = 50
) -> list[CommunityComment]:
    """For First Hello: the newest message of each chat on ``channels`` that nobody has
    touched, written once the account was connected and inside Meta's 24 hours, in a chat
    no person took over, with no message waiting for a person and not one the sales
    assistant took. Decided in code."""
    later = aliased(CommunityComment)
    since = datetime.now(UTC) - WINDOW
    return list(
        await session.scalars(
            select(CommunityComment)
            .join(
                IntegrationAccount,
                IntegrationAccount.id == CommunityComment.integration_account_id,
            )
            .where(
                CommunityComment.brand_id == brand_id,
                CommunityComment.channel.in_(list(channels)),
                CommunityComment.status == "new",
                CommunityComment.category.is_(None),
                CommunityComment.commented_at >= IntegrationAccount.connected_at,
                CommunityComment.commented_at >= since,
                ~exists().where(
                    and_(
                        CommunityChat.integration_account_id
                        == CommunityComment.integration_account_id,
                        CommunityChat.channel == CommunityComment.channel,
                        CommunityChat.chat_ref == CommunityComment.post_ref,
                        CommunityChat.taken_over_by.is_not(None),
                    )
                ),
                # A message the sales assistant took (or answered) is not the manager's.
                ~exists().where(
                    and_(
                        SalesAssistantAnswer.comment_id == CommunityComment.id,
                        SalesAssistantAnswer.status.notin_(("skipped", "failed")),
                    )
                ),
                ~exists().where(
                    and_(
                        later.integration_account_id == CommunityComment.integration_account_id,
                        later.channel == CommunityComment.channel,
                        later.post_ref == CommunityComment.post_ref,
                        later.id != CommunityComment.id,
                        (later.commented_at > CommunityComment.commented_at)
                        | (later.status == "escalated"),
                    )
                ),
            )
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
            .limit(limit)
        )
    )


async def earlier(session: AsyncSession, comment: CommunityComment) -> list[CommunityComment]:
    """The customer's messages before this one in its chat that still wait (new), oldest
    first: one reply answers them all."""
    if comment.channel not in CHANNELS:
        return []
    found = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.integration_account_id == comment.integration_account_id,
                CommunityComment.channel == comment.channel,
                CommunityComment.post_ref == comment.post_ref,
                CommunityComment.id != comment.id,
                CommunityComment.status == "new",
                CommunityComment.commented_at <= comment.commented_at,
            )
            .order_by(CommunityComment.commented_at.desc(), CommunityComment.id.desc())
            .limit(MAX_EARLIER)
        )
    )
    return list(reversed(found))


def disclosure(brand: str, assistant: str | None) -> str:
    """How First Hello says it is automated: at the start of a chat, after a pause, and
    after a person answered (Meta's policy: disclose automation where the law requires it,
    best practice anyway). The brand's own words come from its assistant's name."""
    if assistant:
        return f"Hi, {assistant} here, {brand}'s automated assistant."
    return f"Hi, this is {brand}'s automated assistant."


async def needs_disclosure(session: AsyncSession, comment: CommunityComment) -> bool:
    """Whether First Hello's next reply in this chat says it is automated: no answer of
    First Hello's went in the last 24 hours, or a person answered since its last one."""
    rows = list(
        await session.execute(
            select(CommunityReply.requested_by_agent, CommunityReply.verified_at)
            .join(CommunityComment, CommunityComment.id == CommunityReply.comment_id)
            .where(
                CommunityComment.integration_account_id == comment.integration_account_id,
                CommunityComment.channel == comment.channel,
                CommunityComment.post_ref == comment.post_ref,
                CommunityReply.status == "sent",
                CommunityReply.verified_at.is_not(None),
            )
            .order_by(CommunityReply.verified_at.desc())
            .limit(1)
        )
    )
    if not rows:
        return True
    agent, at = rows[0]
    ours = agent is not None and str(agent).startswith(FIRST_HELLO)
    return not ours or at is None or datetime.now(UTC) - at >= WINDOW


# --- a person takes a chat over --------------------------------------------------------------

# A holding message goes only this soon after the customer's message reached us, so it lands
# well inside Meta's 30 seconds for an automated answer; later, nothing is sent.
HOLD_WITHIN: Final = timedelta(seconds=20)
# The latest a holding message may still go out: Meta's 30 seconds.
HOLD_BY: Final = timedelta(seconds=30)
MAX_HOLDING: Final = 300


async def _chat_row(session: AsyncSession, comment: CommunityComment) -> CommunityChat | None:
    return await session.scalar(
        select(CommunityChat).where(
            CommunityChat.integration_account_id == comment.integration_account_id,
            CommunityChat.channel == comment.channel,
            CommunityChat.chat_ref == comment.post_ref,
        )
    )


async def taken_over(session: AsyncSession, comment: CommunityComment) -> UUID | None:
    """Who took this message's chat over (no automatic reply goes in it), if anyone."""
    if comment.channel not in CHANNELS:
        return None
    row = await _chat_row(session, comment)
    return row.taken_over_by if row is not None else None


async def set_taken_over(
    session: AsyncSession, ctx: OrgContext, comment: CommunityComment, *, on: bool
) -> CommunityChat:
    """A person takes the chat over (``on``) or hands it back to First Hello. Taking over
    stops First Hello's replies in it that have not gone (``mos.community.first_hello``)."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person takes a chat over")
    if comment.channel not in CHANNELS:
        raise ProblemError(422, "not_a_chat", "only a private message's chat can be taken over")
    now = datetime.now(UTC)
    row = await _chat_row(session, comment)
    before = row is not None and row.taken_over_by is not None
    if row is None:
        row = CommunityChat(
            organization_id=comment.organization_id,
            brand_id=comment.brand_id,
            integration_account_id=comment.integration_account_id,
            channel=comment.channel,
            chat_ref=comment.post_ref,
            changed_by=ctx.user_id,
            changed_at=now,
        )
        session.add(row)
    if before != on:
        row.taken_over_by = ctx.user_id if on else None
        row.taken_over_at = now if on else None
        row.changed_by = ctx.user_id
        row.changed_at = now
    await session.flush()
    if before != on:
        # No customer words or ids: the chat row and the message it was changed from.
        await audit.record(
            session,
            ctx,
            "community.chat.taken_over" if on else "community.chat.handed_back",
            "community_chat",
            row.id,
            {"brand_id": str(comment.brand_id), "comment_id": str(comment.id)},
        )
    return row


async def held_this_wait(session: AsyncSession, comment: CommunityComment) -> bool:
    """Whether a holding message already went, or may still go, in this chat since the
    brand last answered it: one per wait, never two."""
    chat = and_(
        CommunityComment.integration_account_id == comment.integration_account_id,
        CommunityComment.channel == comment.channel,
        CommunityComment.post_ref == comment.post_ref,
    )
    answered = await session.scalar(
        select(func.max(CommunityReply.verified_at))
        .join(CommunityComment, CommunityComment.id == CommunityReply.comment_id)
        .where(chat, CommunityReply.status == "sent", ~CommunityReply.holding)
    )
    held = (
        select(CommunityReply.id)
        .join(CommunityComment, CommunityComment.id == CommunityReply.comment_id)
        .where(chat, CommunityReply.holding, CommunityReply.status != "failed")
    )
    if answered is not None:
        held = held.where(CommunityReply.created_at > answered)
    return await session.scalar(held.limit(1)) is not None
