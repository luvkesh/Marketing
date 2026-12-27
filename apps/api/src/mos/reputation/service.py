"""Reviews of the brand's listing and apps (growth backlog G.2.1, G.2.2, G.2.5).

Reviews come in by a connected account's sync (resource ``reviews``), kept once per account
and platform id; a review the platform changed (Google Play reviews can be edited) is updated
and its flags set again. Flags are set in code, never by a model:
- ``complaint``: 1 or 2 stars, or a complaint word the brand's own list holds;
- ``urgent``: an always-human topic (legal, press, safety, refunds: ``escalation_terms@1``,
  the community inbox's rule), whatever the stars;
- ``needs_reply``: it has text and no reply from the brand yet.
The numbers per channel (average rating, reviews, complaint share) are computed here from
the stored reviews; no reviews gives ``unavailable``, never zero. After each sync the stars
and the number of reviews of each day it touched go to measurement
(``mos.measurement.reviews``), which is what Results' "Average review rating" is worked out
from.
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.escalation import escalation
from mos.connectors.sdk import ReviewRead
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.integrations.models import IntegrationAccount
from mos.measurement import reviews as review_totals
from mos.outbox import service as outbox
from mos.reputation.models import MAX_TEXT, Review

RULE = "review_flags@1"
COMPLAINT_STARS = 2
# Words that make a review a complaint whatever its stars (English, then Hindi).
COMPLAINT_WORDS = (
    "worst",
    "terrible",
    "horrible",
    "pathetic",
    "useless",
    "never again",
    "not happy",
    "disappointed",
    "charged twice",
    "no response",
    "nobody answers",
    "बेकार",
    "घटिया",
)
_WORDS = re.compile(
    r"(?<![\w])("
    + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in COMPLAINT_WORDS)
    + r")(?![\w])",
    re.IGNORECASE,
)


def flags(rating: int, text: str, replied: bool) -> list[str]:
    out = []
    if rating <= COMPLAINT_STARS or _WORDS.search(text):
        out.append("complaint")
    if escalation(text) is not None:
        out.append("urgent")
    if text.strip() and not replied:
        out.append("needs_reply")
    return out


def routine(review: Review) -> bool:
    """A reply that could go out without a person at L4 (AUTONOMY_POLICY.md): 4 or 5 stars,
    no complaint and nothing urgent. A complaint's reply never is."""
    return review.rating >= 4 and not ({"complaint", "urgent"} & set(review.flags))


@dataclass(frozen=True)
class Ingested:
    new: int
    changed: int
    complaints: int


def _clip(value: str, n: int) -> str:
    return value if len(value) <= n else value[: n - 1] + "…"


def _day(at: datetime) -> date:
    return at.astimezone(UTC).date()


async def _hand_over_totals(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    sync_run_id: UUID,
    touched: set[date],
) -> None:
    """The touched days' stars and review counts, counted from every review kept (the
    platform may have returned only some of a day's). The first time, every day the account
    has reviews of, each with the run that brought its newest review."""
    source_id, first_time = await review_totals.begin(session, account.id, sync_run_id)
    query = select(Review.reviewed_at, Review.rating, Review.sync_run_id).where(
        Review.integration_account_id == account.id
    )
    if not first_time:
        start = datetime.combine(min(touched), time.min, tzinfo=UTC)
        end = datetime.combine(max(touched), time.min, tzinfo=UTC) + timedelta(days=1)
        query = query.where(Review.reviewed_at >= start, Review.reviewed_at < end)
    kept: dict[date, list[tuple[int, UUID]]] = defaultdict(list)
    for at, rating, run_id in await session.execute(query):
        kept[_day(at)].append((rating, run_id))
    days = {
        day: review_totals.DayTotal(
            count=len(kept[day]),
            points=sum(rating for rating, _ in kept[day]),
            sync_run_id=sync_run_id if day in touched else max(run for _, run in kept[day]),
        )
        for day in (touched | set(kept) if first_time else touched)
    }
    await review_totals.record(session, ctx, source_id, account.id, days)


# Reviews kept per INSERT statement (see ingest).
INSERT_BATCH = 1000


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    sync_run_id: UUID,
    reviews: Sequence[ReviewRead],
) -> Ingested:
    if not reviews:
        return Ingested(0, 0, 0)
    known = {
        r.platform_review_id: r
        for r in await session.scalars(
            select(Review).where(
                Review.integration_account_id == account.id,
                Review.platform_review_id.in_([x.platform_review_id for x in reviews]),
            )
        )
    }
    new_rows: list[dict[str, Any]] = []
    changed = 0
    # Days whose totals may differ now: those the platform returned reviews of, and the
    # earlier day of a review the platform moved.
    touched = {_day(x.reviewed_at) for x in reviews}
    for x in reviews:
        if not 1 <= x.rating <= 5:
            continue  # a platform's answer we cannot read is left out, never guessed
        text = _clip(x.text or "", MAX_TEXT)
        replied = bool(x.reply_text)
        row = known.get(x.platform_review_id)
        if row is None:
            new_rows.append(
                {
                    "id": uuid7(),
                    "organization_id": ctx.org_id,
                    "brand_id": account.brand_id,
                    "integration_account_id": account.id,
                    "sync_run_id": sync_run_id,
                    "platform": account.platform,
                    "channel": account.channel,
                    "platform_review_id": x.platform_review_id,
                    "rating": x.rating,
                    "text": text,
                    "author_name": _clip(x.author_name or "", 200),
                    "reviewed_at": x.reviewed_at,
                    "language": x.language,
                    "reply_text": x.reply_text,
                    "replied_at": x.replied_at,
                    "flags": flags(x.rating, text, replied),
                    "status": "replied" if replied else "new",
                    "data_realm": account.data_realm,
                }
            )
            continue
        if (row.rating, row.text, row.reply_text) != (x.rating, text, x.reply_text):
            row.rating, row.text = x.rating, text
            row.reply_text, row.replied_at = x.reply_text, x.replied_at
            touched.add(_day(row.reviewed_at))
            row.reviewed_at = x.reviewed_at
            row.flags = flags(x.rating, text, replied)
            if replied and row.status == "new":
                row.status = "replied"
            changed += 1
    added: list[tuple[UUID, list[str]]] = []
    # One statement per batch: Postgres takes at most 32,767 values in one statement, which
    # a sync of about 1,700 new reviews (19 columns each) would pass.
    for start in range(0, len(new_rows), INSERT_BATCH):
        statement = (
            insert(Review)
            .values(new_rows[start : start + INSERT_BATCH])
            .on_conflict_do_nothing(
                index_elements=[Review.integration_account_id, Review.platform_review_id]
            )
            .returning(Review.id, Review.flags)
        )
        added += [(rid, list(f)) for rid, f in await session.execute(statement)]
    await session.flush()
    await _hand_over_totals(session, ctx, account, sync_run_id, touched)
    complaints = [str(rid) for rid, f in added if "complaint" in f]
    result = Ingested(len(added), changed, len(complaints))
    if added or changed:
        data = {
            "integration_account_id": str(account.id),
            "sync_run_id": str(sync_run_id),
            "new": result.new,
            "changed": changed,
            "complaints": complaints,
            "rule": RULE,
        }
        await audit.record(
            session, ctx, "reviews.ingested", "integration_account", account.id, data
        )
        await outbox.emit(
            session,
            ctx,
            "reviews.ingested",
            "integration_account",
            account.id,
            data,
            brand_id=account.brand_id,
        )
    return result


def _listed_where(
    brand_id: UUID, status: str | None, flag: str | None, channel: str | None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [Review.brand_id == brand_id]
    if status is not None:
        where.append(Review.status == status)
    if flag is not None:
        where.append(Review.flags.any(flag))  # type: ignore[arg-type]
        if flag == "needs_reply":
            # A review set aside needs nothing: it leaves the "waiting for a reply" list.
            where.append(Review.status != "dismissed")
    if channel is not None:
        where.append(Review.channel == channel)
    return where


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    flag: str | None = None,
    channel: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[Review]:
    """Newest first, one page at a time."""
    q = select(Review).where(*_listed_where(brand_id, status, flag, channel))
    return list(
        await session.scalars(
            q.order_by(Review.reviewed_at.desc(), Review.id.desc()).limit(limit).offset(offset)
        )
    )


async def counted(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    flag: str | None = None,
    channel: str | None = None,
) -> int:
    """How many reviews the same filters as ``listed`` cover."""
    q = (
        select(func.count())
        .select_from(Review)
        .where(*_listed_where(brand_id, status, flag, channel))
    )
    return int(await session.scalar(q) or 0)


async def get(session: AsyncSession, brand_id: UUID, review_id: UUID) -> Review:
    row = await session.get(Review, review_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("review")
    return row


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, review_id: UUID, status: str
) -> Review:
    """A person dismisses a review that needs nothing, or opens it again."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person decides about a review")
    if status not in ("new", "dismissed"):
        raise ProblemError(422, "validation_failed", "dismiss a review or open it again")
    row = await session.get(Review, review_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("review")
    if row.status == "replied":
        raise ProblemError(409, "already_replied", "the brand replied to this review")
    if row.status != status:
        before = row.status
        row.status = status
        row.decided_by = ctx.user_id
        row.decided_at = datetime.now(UTC)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "reviews.decided",
            "review",
            row.id,
            {"before": {"status": before}, "status": status},
        )
    return row


@dataclass(frozen=True)
class ChannelNumbers:
    channel: str
    period_start: date
    period_end: date
    reviews: int
    # None (unavailable) when there were no reviews: missing is not zero.
    average_rating: float | None
    complaint_percent: float | None
    unavailable_reason: str | None
    data_realm: str


async def numbers(
    session: AsyncSession, brand_id: UUID, *, days: int = 28, today: date | None = None
) -> list[ChannelNumbers]:
    """Average rating, reviews and complaint share per channel over the last ``days``,
    computed from the stored reviews (``review-numbers@1``). Demo and live never mix: a
    channel's numbers are per realm."""
    end = today or datetime.now(UTC).date()
    start = end - timedelta(days=days - 1)
    since = datetime.combine(start, datetime.min.time(), tzinfo=UTC)
    channels = {
        (c, r)
        for c, r in await session.execute(
            select(Review.channel, Review.data_realm).where(Review.brand_id == brand_id).distinct()
        )
    }
    rows = list(
        await session.execute(
            select(Review.channel, Review.data_realm, Review.rating, Review.flags).where(
                Review.brand_id == brand_id, Review.reviewed_at >= since
            )
        )
    )
    out = []
    for channel, realm in sorted(channels):
        mine = [(r, f) for c, rl, r, f in rows if c == channel and rl == realm]
        if not mine:
            out.append(
                ChannelNumbers(
                    channel, start, end, 0, None, None, "no reviews in the period", realm
                )
            )
            continue
        avg = round(sum(r for r, _ in mine) / len(mine), 2)
        complaints = sum(1 for _, f in mine if "complaint" in f)
        out.append(
            ChannelNumbers(
                channel,
                start,
                end,
                len(mine),
                avg,
                round(complaints * 100 / len(mine), 1),
                None,
                realm,
            )
        )
    return out
