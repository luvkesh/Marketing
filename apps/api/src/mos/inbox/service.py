"""The brand's one queue of things to answer, read from the modules that own them.

What counts as waiting, and how urgent it is, is decided here in code (no model):

- a comment or WhatsApp message that is ``new`` or ``escalated`` (``community_comment``);
- a review that is ``new``, is urgent, or has no reply yet and carries a flag (``review``);
- a community thread that is ``new``, scored 1 or more, and has no posted reply of the
  brand's (``community_thread``).

Urgency, most urgent first: ``needs_person`` (a comment a rule or a person escalated, by
its status only, as Comments & messages counts it, or a review that names a legal, press,
safety or refund topic), ``complaint``, ``question``, then
``other``. Within one urgency the newest comes first. A WhatsApp message whose customer may
not be messaged comes last and is counted apart (``blocked``), not as waiting.

Each source is read most urgent first in SQL, so an older urgent item is never crowded out
by newer routine ones, and the counts are SQL totals of everything waiting, not of the rows
read (speed hunt 3: a busy brand has 150,000 comments waiting).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, case, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.community import messages, whatsapp
from mos.community import replies as comment_replies
from mos.community.escalation import escalation
from mos.community.models import (
    CommunityComment,
    CommunityDraft,
    CommunityExternalReply,
    CommunityReply,
    CommunityThread,
)
from mos.core.errors import ProblemError
from mos.reputation.models import REPLY_FINAL, Review, ReviewReply

Kind = Literal["comment", "message", "review", "thread"]
Urgency = Literal["needs_person", "complaint", "question", "other"]
Progress = Literal["none", "draft", "approval", "replying", "failed", "answered"]
KINDS: Final = ("comment", "message", "review", "thread")
URGENCIES: Final = ("needs_person", "complaint", "question", "other")
# How many waiting rows each source gives at most, most urgent first; ``more`` says when
# one had more.
PER_SOURCE: Final = 300
_RANK: Final = {u: i for i, u in enumerate(URGENCIES)}
# A comment reply still on its way (not sent, not failed); one waiting for a person's yes
# is told apart, so no one reads "on its way" for a reply that waits for them.
_COMMENT_REPLYING: Final = ("queued", "sending", "unknown")
_AWAITING_APPROVAL: Final = "awaiting_approval"
# A comment reply the platform or the gateway did not send.
_COMMENT_FAILED: Final = ("failed",)


@dataclass(frozen=True)
class Item:
    kind: Kind
    id: UUID
    channel: str
    author: str
    title: str | None
    text: str
    at: datetime
    urgency: Urgency
    status: str
    progress: Progress
    data_realm: str
    why: str | None = None
    rating: int | None = None
    url: str | None = None
    suggested_reply: str | None = None
    contact_id: UUID | None = None
    window_closes_at: datetime | None = None
    reply_blocked: str | None = None
    answered_at: datetime | None = None


@dataclass
class Inbox:
    items: list[Item]
    counts: dict[str, int] = field(default_factory=dict)
    more: bool = False


def _comment_urgency(c: CommunityComment) -> Urgency:
    # Status only: a person who moves an escalated comment back to new has decided it no
    # longer needs a person, even though its category still says escalate.
    if c.status == "escalated":
        return "needs_person"
    if c.category == "complaint":
        return "complaint"
    if c.category == "question" or "?" in c.text:
        return "question"
    return "other"


def _review_urgency(r: Review) -> Urgency:
    if "urgent" in r.flags:
        return "needs_person"
    if "complaint" in r.flags:
        return "complaint"
    if "?" in r.text:
        return "question"
    return "other"


def _review_why(r: Review) -> str | None:
    """For an urgent review, the topic and words that make it one (as for comments)."""
    found = escalation(r.text) if "urgent" in r.flags else None
    return found.because() if found is not None else None


def _thread_urgency(t: CommunityThread) -> Urgency:
    return "question" if t.intent == "asking" else "other"


# The same urgencies in SQL, as the index in ``URGENCIES``: the rows are read most urgent
# first and counted by urgency in the database.
def _comment_rank() -> ColumnElement[int]:
    return case(
        (CommunityComment.status == "escalated", 0),
        (CommunityComment.category == "complaint", 1),
        (
            or_(CommunityComment.category == "question", CommunityComment.text.contains("?")),
            2,
        ),
        else_=3,
    )


def _review_rank() -> ColumnElement[int]:
    return case(
        (Review.flags.contains(["urgent"]), 0),
        (Review.flags.contains(["complaint"]), 1),
        (Review.text.contains("?"), 2),
        else_=3,
    )


def _thread_rank() -> ColumnElement[int]:
    return case((CommunityThread.intent == "asking", 2), else_=3)


def _comment_kind() -> ColumnElement[str]:
    # Private messages: WhatsApp's, Instagram's and Messenger's.
    return case(
        (CommunityComment.channel.in_(messages.PRIVATE_CHANNELS), "message"), else_="comment"
    )


def _comments_waiting(brand_id: UUID, platform: str | None = None) -> list[ColumnElement[bool]]:
    where = [
        CommunityComment.brand_id == brand_id,
        CommunityComment.status.in_(("new", "escalated")),
    ]
    if platform is not None:
        where.append(CommunityComment.channel.in_(messages.PLATFORM_CHANNELS[platform]))
    return where


def _reviews_waiting(brand_id: UUID) -> list[ColumnElement[bool]]:
    return [
        Review.brand_id == brand_id,
        Review.status == "new",
        or_(
            Review.flags.contains(["urgent"]),
            and_(Review.reply_text.is_(None), func.cardinality(Review.flags) > 0),
        ),
    ]


def _threads_waiting(brand_id: UUID) -> list[ColumnElement[bool]]:
    posted = exists().where(
        CommunityExternalReply.thread_id == CommunityThread.id,
        CommunityExternalReply.brand_id == brand_id,
        CommunityExternalReply.status == "posted",
    )
    return [
        CommunityThread.brand_id == brand_id,
        CommunityThread.status == "new",
        CommunityThread.relevance >= 1,
        not_(posted),
    ]


@dataclass(frozen=True)
class _Narrow:
    """The list's filters, applied in SQL so a narrowed list is read from every waiting row."""

    kind: str | None = None
    urgency: str | None = None
    # instagram or facebook: that platform's comments and private messages only.
    platform: str | None = None

    def wants(self, kind: str) -> bool:
        if self.platform is not None and kind in ("review", "thread"):
            return False
        return self.kind is None or self.kind == kind

    def rank(self) -> int | None:
        return None if self.urgency is None else _RANK[self.urgency]


async def _comments(
    session: AsyncSession, brand_id: UUID, narrow: _Narrow
) -> tuple[list[Item], bool]:
    if not (narrow.wants("comment") or narrow.wants("message")):
        return [], False
    query = select(CommunityComment).where(*_comments_waiting(brand_id, narrow.platform))
    if narrow.kind is not None:
        query = query.where(_comment_kind() == narrow.kind)
    if (rank := narrow.rank()) is not None:
        query = query.where(_comment_rank() == rank)
    rows = list(
        await session.scalars(
            query.order_by(
                _comment_rank(), CommunityComment.commented_at.desc(), CommunityComment.id.desc()
            ).limit(PER_SOURCE + 1)
        )
    )
    more = len(rows) > PER_SOURCE
    rows = rows[:PER_SOURCE]
    replying: set[UUID] = set()
    approval: set[UUID] = set()
    latest: dict[UUID, str] = {}
    answered: dict[UUID, datetime] = {}
    for comment_id, status, verified_at in await session.execute(
        select(CommunityReply.comment_id, CommunityReply.status, CommunityReply.verified_at)
        .where(
            CommunityReply.brand_id == brand_id,
            CommunityReply.comment_id.in_([c.id for c in rows]),
        )
        .order_by(CommunityReply.created_at.desc(), CommunityReply.id.desc())
    ):
        if status in _COMMENT_REPLYING:
            replying.add(comment_id)
        elif status == _AWAITING_APPROVAL:
            approval.add(comment_id)
        elif status == "sent" and verified_at is not None:
            answered.setdefault(comment_id, verified_at)
        latest.setdefault(comment_id, status)
    # The latest reply was not sent: say so, so no one thinks the comment was answered.
    failed = {cid for cid, status in latest.items() if status in _COMMENT_FAILED}
    closes = {**await whatsapp.windows(session, rows), **await messages.windows(session, rows)}
    blocked = await comment_replies.stopped(session, rows)
    items = [
        Item(
            kind="message" if c.channel in messages.PRIVATE_CHANNELS else "comment",
            id=c.id,
            channel=c.channel,
            author=c.author_name,
            title=None,
            text=c.text,
            at=c.commented_at,
            urgency=_comment_urgency(c),
            status=c.status,
            progress=_comment_progress(c.id, replying, approval, failed, answered),
            data_realm=c.data_realm,
            why=c.escalated_because,
            suggested_reply=c.suggested_reply,
            contact_id=whatsapp.contact_ref(c),
            window_closes_at=closes.get(c.id),
            reply_blocked=blocked.get(c.id),
            answered_at=answered.get(c.id),
        )
        for c in rows
    ]
    return items, more


def _comment_progress(
    comment_id: UUID,
    replying: set[UUID],
    approval: set[UUID],
    failed: set[UUID],
    answered: dict[UUID, datetime],
) -> Progress:
    if comment_id in replying:
        return "replying"
    if comment_id in approval:
        return "approval"
    if comment_id in failed:
        return "failed"
    # Put back to new after a reply went out: say it was answered, so no one replies twice.
    if comment_id in answered:
        return "answered"
    return "none"


async def _reviews(
    session: AsyncSession, brand_id: UUID, narrow: _Narrow
) -> tuple[list[Item], bool]:
    if not narrow.wants("review"):
        return [], False
    query = select(Review).where(*_reviews_waiting(brand_id))
    if (rank := narrow.rank()) is not None:
        query = query.where(_review_rank() == rank)
    rows = list(
        await session.scalars(
            query.order_by(_review_rank(), Review.reviewed_at.desc(), Review.id.desc()).limit(
                PER_SOURCE + 1
            )
        )
    )
    more = len(rows) > PER_SOURCE
    rows = rows[:PER_SOURCE]
    replying: dict[UUID, str] = {}
    for review_id, status in await session.execute(
        select(ReviewReply.review_id, ReviewReply.status).where(
            ReviewReply.brand_id == brand_id,
            ReviewReply.review_id.in_([r.id for r in rows]),
            ReviewReply.status.not_in(REPLY_FINAL),
        )
    ):
        replying[review_id] = status
    items = [
        Item(
            kind="review",
            id=r.id,
            channel=r.channel,
            author=r.author_name,
            title=None,
            text=r.text,
            at=r.reviewed_at,
            urgency=_review_urgency(r),
            status=r.status,
            progress=(
                "approval"
                if replying.get(r.id) == _AWAITING_APPROVAL
                else "replying"
                if r.id in replying
                else "none"
            ),
            data_realm=r.data_realm,
            why=_review_why(r),
            rating=r.rating,
        )
        for r in rows
    ]
    return items, more


async def _threads(
    session: AsyncSession, brand_id: UUID, narrow: _Narrow
) -> tuple[list[Item], bool]:
    if not narrow.wants("thread"):
        return [], False
    query = select(CommunityThread).where(*_threads_waiting(brand_id))
    if (rank := narrow.rank()) is not None:
        query = query.where(_thread_rank() == rank)
    rows = list(
        await session.scalars(
            query.order_by(
                _thread_rank(), CommunityThread.posted_at.desc(), CommunityThread.id.desc()
            ).limit(PER_SOURCE + 1)
        )
    )
    more = len(rows) > PER_SOURCE
    rows = rows[:PER_SOURCE]
    ids = [t.id for t in rows]
    replies: dict[UUID, str] = {}
    for thread_id, status in await session.execute(
        select(CommunityExternalReply.thread_id, CommunityExternalReply.status).where(
            CommunityExternalReply.brand_id == brand_id,
            CommunityExternalReply.thread_id.in_(ids),
            CommunityExternalReply.status != "failed",
        )
    ):
        # A posted reply answers the thread; one on its way shows as replying.
        if replies.get(thread_id) != "posted":
            replies[thread_id] = status
    drafted = await _ids(
        session,
        select(CommunityDraft.thread_id).where(
            CommunityDraft.brand_id == brand_id,
            CommunityDraft.thread_id.in_(ids),
            CommunityDraft.status == "draft",
            # A draft that failed the checks can never be approved: it waits for no one.
            CommunityDraft.qa_passed.is_(True),
        ),
    )
    items = [
        Item(
            kind="thread",
            id=t.id,
            channel=t.platform,
            author=t.author_handle,
            title=t.title or None,
            text=t.text,
            at=t.posted_at,
            urgency=_thread_urgency(t),
            status=t.status,
            progress=("replying" if t.id in replies else "draft" if t.id in drafted else "none"),
            data_realm=t.data_realm,
            url=t.url,
        )
        for t in rows
        if replies.get(t.id) != "posted"
    ]
    return items, more


async def _ids(session: AsyncSession, query: Select[UUID]) -> set[UUID]:
    return set(await session.scalars(query))


async def _counts(
    session: AsyncSession, brand_id: UUID, read: Iterable[Item], platform: str | None = None
) -> dict[str, int]:
    """In all, by kind and by urgency, and by each ``<kind>:<urgency>`` pair, so a page can
    count one filter's choices within the other filter: totals from the database, over every
    waiting row. A WhatsApp message nobody may answer (the customer stopped messages, or the
    number is on the do-not-contact list) is counted apart, as ``blocked`` (W2-5): it is
    listed, last, but it does not wait for a reply. Whether one is blocked is known only for
    the rows read, so ``blocked`` counts those and the others stay in the totals."""
    counts = dict.fromkeys(("all", "blocked", *KINDS, *URGENCIES), 0)
    counts.update({f"{k}:{u}": 0 for k in KINDS for u in URGENCIES})

    def add(kind: str, rank: int, n: int) -> None:
        urgency = URGENCIES[rank]
        counts["all"] += n
        counts[kind] += n
        counts[urgency] += n
        counts[f"{kind}:{urgency}"] += n

    comment_rank, comment_kind = _comment_rank(), _comment_kind()
    for kind, rank, n in await session.execute(
        select(comment_kind, comment_rank, func.count())
        .where(*_comments_waiting(brand_id, platform))
        .group_by(comment_kind, comment_rank)
    ):
        add(kind, rank, n)
    # Reviews and community threads are on neither Instagram nor Facebook.
    if platform is None:
        review_rank = _review_rank()
        for rank, n in await session.execute(
            select(review_rank, func.count())
            .where(*_reviews_waiting(brand_id))
            .group_by(review_rank)
        ):
            add("review", rank, n)
        thread_rank = _thread_rank()
        for rank, n in await session.execute(
            select(thread_rank, func.count())
            .where(*_threads_waiting(brand_id))
            .group_by(thread_rank)
        ):
            add("thread", rank, n)
    for i in read:
        if i.reply_blocked is not None:
            counts["blocked"] += 1
            add(i.kind, _RANK[i.urgency], -1)
    return counts


async def queue(
    session: AsyncSession,
    brand_id: UUID,
    *,
    kind: str | None = None,
    urgency: str | None = None,
    platform: str | None = None,
    limit: int = 200,
) -> Inbox:
    """Everything waiting for the brand, most urgent first, then newest. ``counts`` are over
    all waiting items, before ``kind`` and ``urgency`` narrow the list; the
    ``<kind>:<urgency>`` pairs give the count within both."""
    if kind is not None and kind not in KINDS:
        raise ProblemError(422, "validation_failed", f"unknown kind {kind!r}")
    if urgency is not None and urgency not in URGENCIES:
        raise ProblemError(422, "validation_failed", f"unknown urgency {urgency!r}")
    if platform is not None and platform not in messages.PLATFORM_CHANNELS:
        raise ProblemError(422, "validation_failed", f"unknown platform {platform!r}")
    narrow = _Narrow(kind, urgency, platform)
    comments, more_comments = await _comments(session, brand_id, narrow)
    reviews, more_reviews = await _reviews(session, brand_id, narrow)
    threads, more_threads = await _threads(session, brand_id, narrow)
    shown = [*comments, *reviews, *threads]
    # Messages nobody may answer come last (W2-5).
    shown.sort(
        key=lambda i: (
            i.reply_blocked is not None,
            _RANK[i.urgency],
            -i.at.timestamp(),
            str(i.id),
        )
    )
    return Inbox(
        items=shown[:limit],
        counts=await _counts(session, brand_id, shown, platform),
        more=more_comments or more_reviews or more_threads or len(shown) > limit,
    )
