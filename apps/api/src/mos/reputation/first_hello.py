"""First Hello on reviews: 4 and 5 star reviews of the brand's listing and apps answered as
soon as they are read (``mos.community.first_hello`` does the same for comments).

A person turns it on for a brand (``set_enabled``, kind ``reviews``). It cannot be turned on
while the community manager (``d9.community_manager``) has no active version delegated
``community.review_reply``. With it on:

1. Every sync that keeps new or changed reviews (``consider``, from
   ``mos.reputation.service.ingest``) starts the community manager on the brand's reviews
   that wait for a first reply: 4 or 5 stars, no complaint, nothing urgent (``routine``), read
   in the last ``RECENT_DAYS`` days. It runs as a ``community_triage`` of kind ``reviews``, at
   most one at a time and ``MAX_DAILY_RUNS`` a day. Reviews with 1 to 3 stars, complaints and
   urgent ones are never given to it: a person answers those.
2. When it has answered (``record_answer``, from the community triage workflow), code decides
   for each review with the same rules as comments (``mos.community.first_hello.decide``): an
   escalation, a customer who asks for a person, a complaint, an unsure reply, a number, a
   link or a promise all go to a person. Only a checked thank-you or simple answer goes on:
   at level 1 it waits on the review as a suggestion; from level 2 it becomes a
   ``community.review_reply`` asked of the Action Gateway in the agent's name
   (``mos.reputation.replies.request_as_agent``), so the brand's level, pauses, policy rules
   and approvals decide whether it goes. At L4 a routine reply goes alone, within 50 a day
   per channel (AUTONOMY_POLICY.md section 5).
3. Right before each attempt, and while it waits for an approval (``recheck``), code checks
   again: a person replied or set the review aside, the review changed and is no longer
   routine, First Hello was turned off, or the level is now 1.

Nothing is sent from here.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import CommunityTriage as TriageAnswer
from mos.agents.contracts import TriageComment, TriagedComment, TriageRequest
from mos.audit import service as audit
from mos.community import first_hello as hello
from mos.community import triage
from mos.community.escalation import escalation
from mos.community.first_hello_models import FirstHelloAnswer
from mos.community.models import MAX_TRIAGE_COMMENTS, OPEN_TRIAGE, CommunityTriage
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.reputation import replies
from mos.reputation.models import REPLY_FINAL, Review, ReviewReply
from mos.reputation.service import routine
from mos.tenancy.models import Brand

KIND: Final = "reviews"
ACTION: Final = replies.ACTION
# Reviews older than this are left for a person: a reply months late reads oddly.
RECENT_DAYS: Final = 30
MAX_DAILY_RUNS: Final = hello.MAX_DAILY_RUNS
PERSON_FIRST: Final = replies.PERSON_FIRST
CHANGED: Final = "The review changed and is no longer a 4 or 5 star one with no complaint."
TURNED_OFF: Final = hello.TURNED_OFF
LOWERED: Final = (
    "The AI level for review replies is now 1 (suggest only): the reply waits on the review."
)
SUGGESTED: Final = (
    "Your AI level for review replies is 1 (suggest only): the reply waits on the review for "
    "you to send."
)


def _as_text(review: Review) -> str:
    """The review as the community manager reads it: its stars first, then its words."""
    return f"(Review, {review.rating} of 5 stars) {review.text.strip()}"


async def level(session: AsyncSession, brand_id: UUID, channel: str) -> int:
    return await hello.level(session, brand_id, channel, ACTION)


async def _channels(session: AsyncSession, brand_id: UUID) -> list[str]:
    """The brand's connected accounts' channels whose connector replies to reviews."""
    found = await session.execute(
        select(IntegrationAccount.channel, IntegrationAccount.platform)
        .where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.status == "connected",
        )
        .distinct()
    )
    out: set[str] = set()
    for channel, platform in found:
        try:
            actions = integrations.connector_for(platform).profile.actions
        except ProblemError:
            continue
        if ACTION in actions:
            out.add(channel)
    return sorted(out)


async def state(session: AsyncSession, brand_id: UUID) -> hello.State:
    row = await hello.setting_of(session, brand_id, KIND)
    return hello.State(
        kind=KIND,
        enabled=row is not None and row.enabled,
        ready=hello.active_agent(ACTION) is not None,
        channels=tuple(
            [
                hello.ChannelLevel(c, await level(session, brand_id, c))
                for c in await _channels(session, brand_id)
            ]
        ),
        changed_by=row.changed_by if row else None,
        changed_at=row.changed_at if row else None,
    )


async def set_enabled(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, enabled: bool
) -> hello.State:
    """A person turns First Hello on or off for reviews. Off fails its replies that have not
    gone; on starts it on the reviews waiting now."""
    before = await hello.save_setting(session, ctx, brand_id, KIND, enabled, action=ACTION)
    if before and not enabled:
        await replies.stop_agent_replies(session, ctx, None, TURNED_OFF, brand_id=brand_id)
    if enabled and not before:
        await consider(session, ctx, brand_id)
    return await state(session, brand_id)


# --- starting the community manager ----------------------------------------------------------


def _waiting(brand_id: UUID, since: datetime) -> list[Any]:
    """Reviews that wait for their first reply and that First Hello may answer."""
    answered = select(FirstHelloAnswer.review_id).where(FirstHelloAnswer.review_id == Review.id)
    in_progress = select(ReviewReply.id).where(
        ReviewReply.review_id == Review.id, ReviewReply.status.not_in(REPLY_FINAL)
    )
    return [
        Review.brand_id == brand_id,
        Review.status == "new",
        Review.reply_text.is_(None),
        Review.rating >= 4,
        Review.flags.any("needs_reply"),  # type: ignore[arg-type]
        ~Review.flags.any("complaint"),  # type: ignore[arg-type]
        ~Review.flags.any("urgent"),  # type: ignore[arg-type]
        Review.reviewed_at >= since,
        ~answered.exists(),
        ~in_progress.exists(),
    ]


async def consider(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID
) -> CommunityTriage | None:
    """Starts the community manager on the brand's reviews waiting for a reply when First
    Hello is on for reviews, none is already reading and today's runs are not used up."""
    setting = await hello.setting_of(session, brand_id, KIND)
    if setting is None or not setting.enabled or hello.active_agent(ACTION) is None:
        return None
    mine = (CommunityTriage.brand_id == brand_id) & (CommunityTriage.kind == KIND)
    open_now = await session.scalar(
        select(func.count())
        .select_from(CommunityTriage)
        .where(mine, CommunityTriage.status.in_(OPEN_TRIAGE))
    )
    if open_now:
        return None  # the open one ends with record_answer, which looks again
    now = datetime.now(UTC)
    runs = await session.scalar(
        select(func.count())
        .select_from(CommunityTriage)
        .where(mine, CommunityTriage.created_at >= now - timedelta(hours=24))
    )
    if (runs or 0) >= MAX_DAILY_RUNS:
        return None
    reviews = list(
        await session.scalars(
            select(Review)
            .where(*_waiting(brand_id, now - timedelta(days=RECENT_DAYS)))
            .order_by(Review.reviewed_at.desc(), Review.id.desc())
            .limit(MAX_TRIAGE_COMMENTS)
        )
    )
    if not reviews:
        return None
    return await triage.record_items(
        session,
        ctx,
        brand_id,
        kind=KIND,
        ids=[r.id for r in reviews],
        realms={r.data_realm for r in reviews},
        who=setting.changed_by,
        auto=True,
    )


async def agent_input(session: AsyncSession, row: CommunityTriage) -> TriageRequest:
    """The reviews of the request that still wait for a reply."""
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    reviews = list(
        await session.scalars(
            select(Review)
            .where(
                Review.id.in_(row.comment_ids),
                *_waiting(row.brand_id, datetime.min.replace(tzinfo=UTC)),
            )
            .order_by(Review.reviewed_at.desc(), Review.id.desc())
        )
    )
    if not reviews:
        raise ProblemError(
            422, "nothing_to_sort", "People answered these reviews before the agent could."
        )
    return TriageRequest(
        brand_name=brand.name,
        language=brand.default_language,
        comments=[
            TriageComment(
                ref=str(r.id),
                channel=r.channel,
                text=_as_text(r)[:10_000],
                reply_limit=replies.limit(r.channel),
            )
            for r in reviews
        ],
    )


# --- what becomes of each suggestion ---------------------------------------------------------


def _reply_problem(review: Review, reply: str | None) -> str | None:
    """Why a suggested reply is not kept, or None to keep it."""
    if reply is None or not reply.strip():
        return None
    match = escalation(reply)
    if match is not None:
        return f"The suggested reply was dropped: {match.because()}."
    most = replies.limit(review.channel)
    if len(reply.strip()) > most:
        return f"The suggested reply was dropped: longer than {most} characters."
    return None


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    triage_id: UUID,
    execution_id: UUID,
    agent_ref: str,
    output: TriageAnswer,
    now: datetime,
) -> CommunityTriage:
    """Decides, in code, what becomes of each review the community manager answered."""
    row = await triage.locked(session, triage_id)
    if row.status not in OPEN_TRIAGE:
        raise ProblemError(409, "triage_closed", "the request is already answered or failed")
    given = set(row.comment_ids)
    items: dict[UUID, TriagedComment] = {}
    for item in output.comments:
        try:
            review_id = UUID(item.ref)
        except ValueError:
            continue
        if review_id in given:
            items.setdefault(review_id, item)
    waiting = {
        r.id: r
        for r in await session.scalars(
            select(Review)
            .where(
                Review.id.in_(list(items)),
                *_waiting(row.brand_id, datetime.min.replace(tzinfo=UTC)),
            )
            .with_for_update(of=Review)
        )
    }
    setting = await hello.setting_of(session, row.brand_id, KIND)
    on = setting is not None and setting.enabled
    levels: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    applied: list[str] = []
    for review_id, item in items.items():
        result: dict[str, Any] = {
            "review_id": str(review_id),
            "category": item.category,
            "confidence": item.confidence,
            "applied": False,
            "reply": False,
            "note": None,
        }
        results.append(result)
        review = waiting.get(review_id)
        if review is None:
            result["note"] = "Someone answered this review first."
            continue
        problem = _reply_problem(review, item.reply)
        reply = item.reply.strip() if item.reply and problem is None else None
        result.update(applied=True, reply=reply is not None, note=problem)
        applied.append(str(review.id))
        if not on:
            decision = hello.Decision("skipped", reason=TURNED_OFF)
        elif problem is not None:
            decision = hello.Decision("handed_off", "needs_check", f"{problem} A person answers.")
        else:
            decision = hello.decide(
                category=item.category, confidence=item.confidence, comment=review.text, reply=reply
            )
        answer = FirstHelloAnswer(
            id=uuid7(),
            organization_id=row.organization_id,
            brand_id=row.brand_id,
            review_id=review.id,
            triage_id=row.id,
            channel=review.channel,
            status=decision.status,
            category=item.category,
            confidence=item.confidence,
            answer=reply,
            handoff_code=decision.code,
            reason=decision.reason,
            agent_ref=agent_ref,
            data_realm=review.data_realm,
        )
        if decision.status == "ask":
            assert reply is not None  # noqa: S101 (decide)
            if review.channel not in levels:
                levels[review.channel] = await level(session, row.brand_id, review.channel)
            if levels[review.channel] < hello.ASK_FROM_LEVEL:
                answer.status = "suggested"
                answer.reason = SUGGESTED
            else:
                try:
                    async with session.begin_nested():
                        asked = await replies.request_as_agent(
                            session,
                            ctx,
                            review,
                            text=reply,
                            agent_ref=agent_ref,
                            starter=row.requested_by,
                            idempotency_key=f"first-hello:review:{review.id}",
                        )
                    answer.status = "replied"
                    answer.review_reply_id = asked.reply.id
                except ProblemError as problem_error:
                    answer.status = "handed_off"
                    answer.handoff_code = "not_sent"
                    answer.reason = f"Not sent: {problem_error.title}."[:1000]
        session.add(answer)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "first_hello.decided",
            "first_hello_answer",
            answer.id,
            {
                "brand_id": str(row.brand_id),
                "review_id": str(review.id),
                "triage_id": str(row.id),
                "status": answer.status,
                "handoff_code": answer.handoff_code,
                "rule": decision.rule,
                "review_reply_id": str(answer.review_reply_id) if answer.review_reply_id else None,
            },
        )
    await triage.finish(session, ctx, row, execution_id, agent_ref, results, applied, now)
    await consider(session, ctx, row.brand_id)
    return row


# --- reading ---------------------------------------------------------------------------------


async def details(
    session: AsyncSession, answers: list[FirstHelloAnswer]
) -> dict[UUID, hello.Detail]:
    """The review's words (with its stars) and how long the reply took, for each answer."""
    reviews = {
        r.id: r
        for r in await session.scalars(
            select(Review).where(Review.id.in_({a.review_id for a in answers if a.review_id}))
        )
    }
    reply_ids = {a.review_reply_id for a in answers if a.review_reply_id}
    sent = {
        r.id: r.verified_at
        for r in await session.scalars(
            select(ReviewReply).where(ReviewReply.id.in_(reply_ids), ReviewReply.status == "sent")
        )
    }
    out: dict[UUID, hello.Detail] = {}
    for answer in answers:
        review = reviews.get(answer.review_id) if answer.review_id else None
        if review is None:
            continue
        verified = sent.get(answer.review_reply_id) if answer.review_reply_id else None
        out[answer.id] = hello.Detail(
            text=_as_text(review),
            post_text=None,
            replied_in_seconds=hello.seconds(review.reviewed_at, verified) if verified else None,
        )
    return out


async def speed(session: AsyncSession, brand_id: UUID) -> hello.Speed:
    """How fast First Hello's review replies confirmed in the last 24 hours went."""
    since = datetime.now(UTC) - timedelta(hours=24)
    rows = (
        await session.execute(
            select(Review.reviewed_at, ReviewReply.verified_at, ReviewReply.data_realm)
            .join(FirstHelloAnswer, FirstHelloAnswer.review_reply_id == ReviewReply.id)
            .join(Review, Review.id == FirstHelloAnswer.review_id)
            .where(
                FirstHelloAnswer.brand_id == brand_id,
                ReviewReply.status == "sent",
                ReviewReply.verified_at >= since,
            )
        )
    ).all()
    return hello.speed_of([(a, b, c) for a, b, c in rows])


# --- before each attempt ---------------------------------------------------------------------


async def recheck(
    session: AsyncSession, ctx: OrgContext, reply: ReviewReply, review: Review
) -> str | None:
    """Right before First Hello's reply to a review is asked of the gateway or sent (and while
    it waits for an approval): why it must not go now, if so. None when it may go."""
    answer = await session.scalar(
        select(FirstHelloAnswer)
        .where(FirstHelloAnswer.review_reply_id == reply.id)
        .with_for_update()
    )
    if answer is None:
        return None
    why: str | None = None
    if review.status != "new" or review.reply_text:
        why = PERSON_FIRST
    elif not routine(review):
        why = CHANGED
    else:
        setting = await hello.setting_of(session, answer.brand_id, KIND)
        if setting is None or not setting.enabled:
            why = TURNED_OFF
        elif await level(session, answer.brand_id, reply.channel) < hello.ASK_FROM_LEVEL:
            why = LOWERED
    if why is not None and answer.status == "replied":
        await hello.skip(session, ctx, answer, why)
    return why


async def reply_stopped(
    session: AsyncSession, ctx: OrgContext, reply_id: UUID, reason: str
) -> None:
    """First Hello's reply to a review was stopped before it went."""
    answer = await session.scalar(
        select(FirstHelloAnswer)
        .where(FirstHelloAnswer.review_reply_id == reply_id)
        .with_for_update()
    )
    if answer is not None and answer.status == "replied":
        await hello.skip(session, ctx, answer, reason)
