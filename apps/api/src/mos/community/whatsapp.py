"""WhatsApp messages in the community inbox (backlog 6.6.3).

Messages customers send the brand's WhatsApp number arrive with the account's sync (the
``messages`` resource; Meta's webhook bodies, read by ``mos.connectors.whatsapp_cloud``) and
are kept in the community inbox, one conversation per customer (``post_ref``
``chat:<author>``). A customer who shares a number is the brand's contact with that number,
made when there is none (``source`` whatsapp, no consent: writing to the brand is not consent
to marketing), so the inbox never stores the number itself (``author_ref``
``contact:<id>``); one Meta names only by its business-scoped user id is ``bsuid:<id>``.

A message that only asks to stop (``STOP``, "unsubscribe", "बंद करो": ``parse.is_stop``)
records an opt-out for WhatsApp marketing (method ``whatsapp_stop``), which suppresses the
number for the whole organization, and is marked handled with a note; nobody needs to answer
it. One that may ask to stop ("Cancel", "Please stop sending me these offers":
``parse.maybe_stop``) goes to a person instead, with a note: a permanent opt-out is never
recorded by guessing.
A message that only asks to start again (``START``, "शुरू करो": ``parse.is_start``) takes
back the customer's own stop (``contacts.rejoin``, method ``whatsapp_start``) and is marked
handled the same way.

Replies are ``whatsapp.reply`` actions (``mos.community.replies``), free-form text that
Meta delivers only inside the customer service window: 24 hours from the customer's newest
message. Outside it only an approved template may go, which is a broadcast (6.6.2).
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community import service as community
from mos.community.models import CommunityComment
from mos.connectors.sdk import CommentDraft, InboundMessage
from mos.connectors.whatsapp_cloud import parse
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox

CHANNEL = "whatsapp"
CONTACT = "contact:"
USER = "bsuid:"
# Meta's customer service window: free-form messages go for this long after the customer's
# newest message.
WINDOW = timedelta(hours=24)
STOPPED = "Asked to stop marketing messages: WhatsApp opt-out recorded and the number suppressed."
STARTED = "Asked to get offers again: their stop is taken back and their earlier yes stands again."
STARTED_NO_CONSENT = (
    "Asked to get offers again: taken off the do-not-contact list. They never agreed to "
    "marketing before, so record their yes on their contact page before sending offers."
)
STOPPED_NO_NUMBER = (
    "Asked to stop marketing messages. Meta shares no phone number for this customer, so "
    "there is no number to suppress; they are not one of the brand's contacts."
)


MAYBE_STOP_RULE = "whatsapp_opt_out_words@1"
MAYBE_STOPPED = (
    "This may ask to stop marketing messages. If it does, record the opt-out on their contact"
    " page; if it is about a booking, answer it."
)


def conversation(author_ref: str) -> str:
    return f"chat:{author_ref}"


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    sync_run_id: UUID,
    messages: Sequence[InboundMessage],
) -> community.Ingested:
    """Keep the messages a sync read (each once) and act on the new ones that ask to stop."""
    drafts: list[CommentDraft] = []
    senders: dict[str, Contact | None] = {}
    for m in messages:
        contact = None
        if m.wa_id is not None:
            if m.wa_id not in senders:
                senders[m.wa_id] = await contacts.of_whatsapp_sender(
                    session,
                    ctx,
                    account.brand_id,
                    m.wa_id,
                    m.profile_name,
                    realm=account.data_realm,
                )
            contact = senders[m.wa_id]
        if contact is not None:
            author = f"{CONTACT}{contact.id}"
        elif m.user_id is not None:
            author = f"{USER}{m.user_id}"
        else:
            continue
        drafts.append(
            CommentDraft(
                platform_comment_id=m.platform_message_id,
                post_ref=conversation(author),
                author_ref=author,
                author_name=m.profile_name or (contact.name if contact else None) or "Customer",
                text=m.text,
                commented_at=m.sent_at,
            )
        )
    result = await community.ingest(session, ctx, account, sync_run_id, drafts)
    # Oldest first: Meta does not promise webhook order, and a STOP sent after a START in
    # the same sync must be the one that stands (t3-5).
    for draft in sorted(drafts, key=lambda d: d.commented_at):
        comment_id = result.added.get(draft.platform_comment_id)
        if comment_id is None:
            continue
        if parse.is_stop(draft.text):
            await _stop(session, ctx, comment_id, draft)
        elif comment_id is not None and parse.is_start(draft.text):
            await _start(session, ctx, comment_id, draft)
        elif (words := parse.maybe_stop(draft.text)) is not None:
            await _maybe_stop(session, ctx, comment_id, words)
    return result


async def _maybe_stop(session: AsyncSession, ctx: OrgContext, comment_id: UUID, words: str) -> None:
    """A message that may ask to stop ("Cancel", "please stop sending these") goes to a
    person, who records the opt-out if that is what was meant: no opt-out is recorded by
    guessing, and the sales assistant leaves it alone (it only reads new messages)."""
    comment = await session.get(CommunityComment, comment_id, with_for_update=True)
    assert comment is not None  # noqa: S101 (just kept)
    if comment.status != "new":
        return
    comment.status = "escalated"
    comment.category = "escalate"
    comment.categorized_by = "rule"
    comment.escalated_because = f"{MAYBE_STOP_RULE}: a request to stop messages ({words})"[:300]
    comment.note = MAYBE_STOPPED
    await session.flush()
    data = {"before": {"status": "new"}, "status": "escalated", "because": "whatsapp_maybe_stop"}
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


async def _stop(
    session: AsyncSession, ctx: OrgContext, comment_id: UUID, draft: CommentDraft
) -> None:
    comment = await session.get(CommunityComment, comment_id, with_for_update=True)
    assert comment is not None  # noqa: S101 (just kept)
    note = STOPPED_NO_NUMBER
    contact = await author_contact(session, comment)
    if contact is not None and contact.phone is not None:
        await contacts.record_consent(
            session,
            ctx,
            contact,
            contacts.ConsentIn(
                channel=CHANNEL,
                status="opted_out",
                method="whatsapp_stop",
                evidence=f'Sent "{draft.text.strip()[:60]}" to the brand\'s WhatsApp number.',
                occurred_at=min(draft.commented_at, datetime.now(UTC)),
            ),
            methods=("whatsapp_stop",),
            source_ref=f"whatsapp:{draft.platform_comment_id}"[:100],
        )
        note = STOPPED
    await _handled(session, ctx, comment, note, "whatsapp_stop")


async def _start(
    session: AsyncSession, ctx: OrgContext, comment_id: UUID, draft: CommentDraft
) -> None:
    comment = await session.get(CommunityComment, comment_id, with_for_update=True)
    assert comment is not None  # noqa: S101 (just kept)
    contact = await author_contact(session, comment)
    if contact is None or contact.phone is None:
        return  # nobody to take off the list: a person reads it as any message
    done = await contacts.rejoin(
        session,
        ctx,
        contact,
        CHANNEL,
        "whatsapp_start",
        f'Sent "{draft.text.strip()[:60]}" to the brand\'s WhatsApp number.',
        source_ref=f"whatsapp:{draft.platform_comment_id}"[:100],
        occurred_at=min(draft.commented_at, datetime.now(UTC)),
    )
    if done.agreed:
        note = STARTED
    elif done.lifted:
        note = STARTED_NO_CONSENT
    else:
        return  # nothing of theirs to take back: a person reads it
    await _handled(session, ctx, comment, note, "whatsapp_start")


async def _handled(
    session: AsyncSession, ctx: OrgContext, comment: CommunityComment, note: str, because: str
) -> None:
    before = comment.status
    comment.status = "handled"
    comment.note = note
    comment.decided_at = datetime.now(UTC)
    await session.flush()
    data = {"before": {"status": before}, "status": "handled", "because": because}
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


async def waiting_stops(
    session: AsyncSession, brand_id: UUID, contact_ids: Sequence[UUID]
) -> set[UUID]:
    """Which of these contacts wrote the brand a message that may ask to stop
    (``parse.maybe_stop``) that still waits for a person: broadcasts hold them out (W2-2)
    until someone answers it, dismisses it or records the opt-out. Nothing is recorded on the
    contact: once the message is decided the hold is gone."""
    if not contact_ids:
        return set()
    refs = {f"{CONTACT}{i}": i for i in contact_ids}
    found = await session.scalars(
        select(CommunityComment.author_ref)
        .where(
            CommunityComment.brand_id == brand_id,
            CommunityComment.channel == CHANNEL,
            CommunityComment.status == "escalated",
            CommunityComment.escalated_because.startswith(f"{MAYBE_STOP_RULE}:"),
            CommunityComment.author_ref.in_(list(refs)),
        )
        .distinct()
    )
    return {refs[ref] for ref in found}


def contact_ref(comment: CommunityComment) -> UUID | None:
    """The contact a WhatsApp message names as its sender (who may since be deleted)."""
    if comment.channel != CHANNEL or not comment.author_ref.startswith(CONTACT):
        return None
    try:
        return UUID(comment.author_ref.removeprefix(CONTACT))
    except ValueError:
        return None


async def author_contact(session: AsyncSession, comment: CommunityComment) -> Contact | None:
    """The brand's contact who wrote a WhatsApp message, while they are one."""
    contact_id = contact_ref(comment)
    if contact_id is None:
        return None
    found = await session.get(Contact, contact_id)
    return found if found is not None and found.brand_id == comment.brand_id else None


async def windows(
    session: AsyncSession, comments: Iterable[CommunityComment]
) -> dict[UUID, datetime]:
    """When each WhatsApp message's customer service window closes: 24 hours after the
    newest message from the same customer on the same number."""
    wanted = [c for c in comments if c.channel == CHANNEL]
    if not wanted:
        return {}
    keys = sorted({(c.integration_account_id, c.author_ref) for c in wanted})
    newest = {
        (account_id, author): at
        for account_id, author, at in await session.execute(
            select(
                CommunityComment.integration_account_id,
                CommunityComment.author_ref,
                func.max(CommunityComment.commented_at),
            )
            .where(
                CommunityComment.channel == CHANNEL,
                tuple_(CommunityComment.integration_account_id, CommunityComment.author_ref).in_(
                    keys
                ),
            )
            .group_by(CommunityComment.integration_account_id, CommunityComment.author_ref)
        )
    }
    return {
        c.id: newest[(c.integration_account_id, c.author_ref)] + WINDOW
        for c in wanted
        if (c.integration_account_id, c.author_ref) in newest
    }


async def window_closes(session: AsyncSession, comment: CommunityComment) -> datetime | None:
    return (await windows(session, [comment])).get(comment.id)
