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

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import CommunityComment, CommunityReply
from mos.core.db import OrgContext
from mos.core.errors import not_found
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


@dataclass(frozen=True)
class Chat:
    channel: str
    account_name: str
    author: str
    data_realm: str
    window_closes_at: datetime | None
    lines: list[ChatLine]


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
            )
        )
    lines.sort(key=lambda line: (line.at, str(line.id)))
    closes = (await windows(session, [found])).get(found.id) if found.channel in CHANNELS else None
    return Chat(
        found.channel,
        account.display_name,
        found.author_name,
        found.data_realm,
        closes,
        lines,
    )
