"""Private messages on Instagram and Facebook Messenger (First Hello part 4), kept as
``community_comment`` rows on their own channels, one conversation per ``post_ref``
(agreed with Lead Hunter, ``mos.leads.hunter.CHAT_CHANNELS``). They are personal data: kept
per brand, never written to logs or audit data, and a message the customer unsends is
deleted from our copy at once."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import CommunityComment
from mos.core.db import OrgContext

INSTAGRAM_DM: Final = "instagram_dm"
MESSENGER: Final = "messenger"
CHANNELS: Final = (INSTAGRAM_DM, MESSENGER)
# Replies to private messages (24-hour window, disclosure, holding message) come with First
# Hello's message switches; until then no connector offers this action, so none is sent.
REPLY: Final = "community.message_reply"
UNSENT: Final = "The customer unsent this message, so its words were deleted."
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
