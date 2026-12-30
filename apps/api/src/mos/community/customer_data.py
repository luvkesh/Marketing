"""One customer's comments and private messages, exported or erased at their request (First
Hello part 4; the owner: export and delete "should also be customer wise").

A customer is who wrote a comment or message, as one connected account knows them: the
account and the platform's id for the person (``author_ref``). Export gives everything the
brand keeps from and to them on that account: their comments and messages and the brand's
replies, with who sent each. Erase deletes their words and name from every row First Hello,
the Inbox and the sales assistant keep (the rows stay, empty, so a read of the same messages
again changes nothing), stops any reply to them that has not gone, and leaves the shape Lead
Hunter clears its own excerpts on (status ``dismissed``, text empty). Audit events carry
counts only, never the customer's words or ids.

Not covered here: the brand's contact list (``mos.contacts``), and the AI's own run records,
which keep the inputs they were given until the organization's data is deleted."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community import replies
from mos.community.assistant_models import SalesAssistantAnswer
from mos.community.first_hello_models import FirstHelloAnswer
from mos.community.models import CommunityComment, CommunityReply
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.iam.models import AppUser
from mos.integrations.models import IntegrationAccount

ERASED: Final = "Erased at the customer's request: their words and name were deleted."
ERASED_AUTHOR: Final = "erased"
STOPPED: Final = "The customer's data was erased at their request, so this reply was not sent."
# The most of one customer's rows one export or erase covers.
MAX_ROWS: Final = 5_000


@dataclass(frozen=True)
class Written:
    id: UUID
    channel: str
    text: str
    at: datetime
    status: str


@dataclass(frozen=True)
class Answered:
    id: UUID
    to: UUID
    text: str
    at: datetime
    status: str
    sent_by: Literal["person", "ai"]
    who: str


@dataclass(frozen=True)
class CustomerExport:
    account_name: str
    platform: str
    name: str
    made_at: datetime
    written: list[Written]
    replies: list[Answered]


async def _theirs(
    session: AsyncSession, brand_id: UUID, comment_id: UUID
) -> tuple[CommunityComment, list[CommunityComment]]:
    found = await session.get(CommunityComment, comment_id)
    if found is None or found.brand_id != brand_id:
        raise not_found("comment")
    if found.author_ref == ERASED_AUTHOR:
        raise ProblemError(409, "already_erased", "this customer's data was already erased")
    rows = list(
        await session.scalars(
            select(CommunityComment)
            .where(
                CommunityComment.brand_id == brand_id,
                CommunityComment.integration_account_id == found.integration_account_id,
                CommunityComment.author_ref == found.author_ref,
            )
            .order_by(CommunityComment.commented_at, CommunityComment.id)
            .limit(MAX_ROWS)
            .with_for_update()
        )
    )
    return found, rows


async def export(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, comment_id: UUID
) -> CustomerExport:
    """Everything kept from and to the customer who wrote ``comment_id``."""
    found, made = await _gather(session, brand_id, comment_id)
    await audit.record(
        session,
        ctx,
        "community.customer.exported",
        "community_comment",
        found.id,
        {"brand_id": str(brand_id), "messages": len(made.written), "replies": len(made.replies)},
    )
    return made


async def copy_of(session: AsyncSession, brand_id: UUID, comment_id: UUID) -> CustomerExport:
    """The same as ``export``, unaudited: the proof copy an erase keeps (its own audit event
    names the copy)."""
    return (await _gather(session, brand_id, comment_id))[1]


async def _gather(
    session: AsyncSession, brand_id: UUID, comment_id: UUID
) -> tuple[CommunityComment, CustomerExport]:
    found, rows = await _theirs(session, brand_id, comment_id)
    account = await session.get(IntegrationAccount, found.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK)
    sent = list(
        await session.execute(
            select(CommunityReply, AppUser.name)
            .join(AppUser, AppUser.id == CommunityReply.requested_by)
            .where(CommunityReply.comment_id.in_([c.id for c in rows]))
            .order_by(CommunityReply.created_at, CommunityReply.id)
        )
    )
    made = CustomerExport(
        account_name=account.display_name,
        platform=account.platform,
        name=found.author_name,
        made_at=datetime.now(UTC),
        written=[Written(c.id, c.channel, c.text, c.commented_at, c.status) for c in rows],
        replies=[
            Answered(
                r.id,
                r.comment_id,
                r.text,
                r.verified_at or r.created_at,
                r.status,
                "ai" if r.requested_by_agent else "person",
                "AI" if r.requested_by_agent else (name or "A teammate"),
            )
            for r, name in sent
        ],
    )
    return found, made


@dataclass(frozen=True)
class Erased:
    messages: int
    replies: int
    stopped: int
    leads: int
    transcripts: int
    runs: int


@dataclass(frozen=True)
class Person:
    author_ref: str
    channels: list[str]


async def person(session: AsyncSession, brand_id: UUID, comment_id: UUID) -> Person:
    """Who wrote ``comment_id`` and on which channels they wrote on that account, so a layer
    above can erase other modules' copies of them (Lead Hunter's leads) before ``erase``
    overwrites ``author_ref``."""
    found, rows = await _theirs(session, brand_id, comment_id)
    return Person(found.author_ref, sorted({row.channel for row in rows}))


async def erase(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    comment_id: UUID,
    *,
    leads: int = 0,
    proof_key: str | None = None,
) -> Erased:
    """Deletes the words and name of the customer who wrote ``comment_id`` from every row
    kept for them on that account, and stops any reply to them that has not gone."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person erases a customer's data")
    found, rows = await _theirs(session, brand_id, comment_id)
    ids = [c.id for c in rows]
    waiting = list(
        await session.scalars(
            select(CommunityReply)
            .where(
                CommunityReply.comment_id.in_(ids),
                CommunityReply.status.in_(("queued", "awaiting_approval")),
            )
            .with_for_update()
        )
    )
    for reply in waiting:
        await replies.cancel(session, ctx, reply, STOPPED)
    now = datetime.now(UTC)
    for row in rows:
        row.text = ""
        row.author_name = ""
        row.author_ref = ERASED_AUTHOR
        row.note = ERASED
        row.suggested_reply = None
        row.suggestion_note = None
        row.escalated_because = None
        if row.status != "dismissed":
            row.status = "dismissed"
            row.decided_at = now
            row.decided_by = None
    answered = await session.execute(
        update(CommunityReply).where(CommunityReply.comment_id.in_(ids)).values(text="")
    )
    await session.execute(
        update(FirstHelloAnswer).where(FirstHelloAnswer.comment_id.in_(ids)).values(answer=None)
    )
    await session.execute(
        update(SalesAssistantAnswer)
        .where(SalesAssistantAnswer.comment_id.in_(ids))
        .values(answer=None)
    )
    # The AI's records of its work on these comments (model transcripts, agent run outputs).
    ai = (
        await session.execute(
            text("SELECT transcripts, runs FROM mos_erase_ai_records(:brand, :refs)"),
            {"brand": brand_id, "refs": [str(i) for i in ids]},
        )
    ).one()
    await session.flush()
    done = Erased(len(rows), answered.rowcount or 0, len(waiting), leads, ai.transcripts, ai.runs)  # type: ignore[attr-defined]
    await audit.record(
        session,
        ctx,
        "community.customer.erased",
        "community_comment",
        found.id,
        {
            "brand_id": str(brand_id),
            "messages": done.messages,
            "replies": done.replies,
            "stopped": done.stopped,
            "leads": done.leads,
            "ai_transcripts": done.transcripts,
            "ai_runs": done.runs,
            # The proof copy (mos.community.erasure_proofs): a storage key, no customer words.
            "proof_key": proof_key,
        },
    )
    return done
