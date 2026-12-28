"""Praise Posts (backlog RM.2): good reviews as quotes, only with their writer's yes.

A quote is made from one 4 or 5 star review once the person who wrote it has said the
business may use their words: Google's guidance is that a review belongs to its writer and
using it in ads, on a website or in print needs their permission (the usual way is to ask in
a reply to the review; ``ask_words`` gives the words). Recording the yes is a person's act,
never an agent's, and says how it was given.

The quote's words are a part of the review exactly as written (``excerpt_problem``): picked,
never reworded. The writer is named as they agreed: full name, first name and initial, or
not at all. Withdrawing takes the quote off the wall at once and stops new pictures; the row
stays as the record of what was agreed and when.

All of it is deterministic code: no model chooses, rewrites or rates anything here.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.praise.models import MAX_EXCERPT, MIN_EXCERPT, PraiseQuote
from mos.reputation.models import Review

GOOD: Final = 4
WALL_LIMIT: Final = 60
CANDIDATE_LIMIT: Final = 50
NameStyle = Literal["full", "first_initial", "anonymous"]
PermissionHow = Literal["review_reply", "message", "in_person", "other"]
Style = Literal["night", "paper", "sky", "leaf"]
_SPACE = re.compile(r"\s+")


class PraiseQuoteIn(BaseModel):
    review_id: UUID
    excerpt: str = Field(
        min_length=MIN_EXCERPT,
        max_length=MAX_EXCERPT,
        description="A part of the review, word for word (spaces may differ).",
    )
    name_style: NameStyle
    permission_how: PermissionHow = Field(
        description="How the writer said yes: in a reply to the review, a message, in person."
    )
    permission_note: str = Field(
        min_length=3,
        max_length=500,
        description="What they said and when, so the yes can be shown later.",
    )
    on_wall: bool = True
    style: Style = "night"


class PraiseQuoteChange(BaseModel):
    excerpt: str | None = Field(default=None, min_length=MIN_EXCERPT, max_length=MAX_EXCERPT)
    name_style: NameStyle | None = None
    on_wall: bool | None = None
    style: Style | None = None


def normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def excerpt_problem(review_text: str, excerpt: str) -> str | None:
    """None when the excerpt is a part of the review word for word, else the rule broken."""
    words = normal(excerpt)
    if not MIN_EXCERPT <= len(words) <= MAX_EXCERPT:
        return "excerpt_length"
    if words not in normal(review_text):
        return "not_their_words"
    return None


def shown_name(author: str, style: str) -> str | None:
    """How the writer is named on a quote, as they agreed."""
    name = normal(author)
    if style == "anonymous" or not name:
        return None
    if style == "full":
        return name
    parts = name.split(" ")
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0].upper()}."


def ask_words(author: str, brand: str) -> str:
    """A reply that asks the writer's permission, to post under their review."""
    first = normal(author).split(" ")[0] if normal(author) else "there"
    return (
        f"Thank you so much, {first}! Would you be happy for {brand} to share your kind "
        "words on our website and social pages? Just reply here to let us know, and tell us "
        "whether to use your full name, your first name only, or no name at all."
    )


async def _review(session: AsyncSession, brand_id: UUID, review_id: UUID) -> Review:
    review = await session.get(Review, review_id)
    if review is None or review.brand_id != brand_id:
        raise not_found("review")
    return review


async def get(session: AsyncSession, brand_id: UUID, quote_id: UUID) -> PraiseQuote:
    quote = await session.get(PraiseQuote, quote_id, with_for_update=True)
    if quote is None or quote.brand_id != brand_id:
        raise not_found("quote")
    return quote


def _person(ctx: OrgContext) -> UUID:
    # The writer's yes is recorded by a person who heard it, never by an agent.
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "people_only", "only a person can record a reviewer's yes")
    return ctx.actor_id


def _check_excerpt(review: Review, excerpt: str) -> str:
    problem = excerpt_problem(review.text, excerpt)
    if problem == "not_their_words":
        raise ProblemError(
            422, problem, "the words must be a part of the review, exactly as written"
        )
    if problem is not None:
        raise ProblemError(
            422, problem, f"pick between {MIN_EXCERPT} and {MAX_EXCERPT} letters of the review"
        )
    return normal(excerpt)


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: PraiseQuoteIn
) -> PraiseQuote:
    """Records the writer's yes and makes the quote. 404 for a review that is not the
    brand's; 422 ``not_good`` below 4 stars, ``not_their_words``, ``excerpt_length``; 409
    ``already_made`` (one quote per review, withdrawn ones included)."""
    person = _person(ctx)
    review = await _review(session, brand_id, body.review_id)
    if review.rating < GOOD:
        raise ProblemError(422, "not_good", "only 4 and 5 star reviews become quotes")
    excerpt = _check_excerpt(review, body.excerpt)
    if await session.scalar(select(PraiseQuote.id).where(PraiseQuote.review_id == review.id)):
        raise ProblemError(409, "already_made", "this review already has a quote")
    quote = PraiseQuote(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        review_id=review.id,
        rating=review.rating,
        channel=review.channel,
        reviewed_at=review.reviewed_at,
        status="allowed",
        excerpt=excerpt,
        name_style=body.name_style,
        shown_name=shown_name(review.author_name, body.name_style),
        permission_how=body.permission_how,
        permission_note=body.permission_note.strip(),
        recorded_by=person,
        on_wall=body.on_wall,
        style=body.style,
        version=1,
        data_realm=review.data_realm,
    )
    session.add(quote)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "praise_quote.allowed",
        "praise_quote",
        quote.id,
        {
            "brand_id": str(brand_id),
            "review_id": str(review.id),
            "permission_how": body.permission_how,
            "name_style": body.name_style,
            "on_wall": body.on_wall,
        },
    )
    return quote


async def change(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, quote_id: UUID, body: PraiseQuoteChange
) -> PraiseQuote:
    """Changes the words, the name, the style or the wall. 409 ``withdrawn``."""
    _person(ctx)
    quote = await get(session, brand_id, quote_id)
    if quote.status != "allowed":
        raise ProblemError(409, "withdrawn", "the writer took their permission back")
    changed: list[str] = []
    if body.excerpt is not None:
        review = await _review(session, brand_id, quote.review_id)
        excerpt = _check_excerpt(review, body.excerpt)
        if excerpt != quote.excerpt:
            quote.excerpt = excerpt
            changed.append("excerpt")
    if body.name_style is not None and body.name_style != quote.name_style:
        review = await _review(session, brand_id, quote.review_id)
        quote.name_style = body.name_style
        quote.shown_name = shown_name(review.author_name, body.name_style)
        changed.append("name_style")
    if body.on_wall is not None and body.on_wall != quote.on_wall:
        quote.on_wall = body.on_wall
        changed.append("on_wall")
    if body.style is not None and body.style != quote.style:
        quote.style = body.style
        changed.append("style")
    if not changed:
        return quote
    quote.version += 1
    await session.flush()
    await audit.record(
        session,
        ctx,
        "praise_quote.changed",
        "praise_quote",
        quote.id,
        {"brand_id": str(brand_id), "changed": changed, "version": quote.version},
    )
    return quote


async def withdraw(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, quote_id: UUID
) -> PraiseQuote:
    """The writer changed their mind: off the wall at once, no new pictures. Pictures already
    made stay in the media library for the business to take down where it used them."""
    person = _person(ctx)
    quote = await get(session, brand_id, quote_id)
    if quote.status == "withdrawn":
        return quote
    quote.status = "withdrawn"
    quote.on_wall = False
    quote.withdrawn_at = datetime.now(UTC)
    quote.withdrawn_by = person
    quote.version += 1
    await session.flush()
    await audit.record(
        session,
        ctx,
        "praise_quote.withdrawn",
        "praise_quote",
        quote.id,
        {"brand_id": str(brand_id), "review_id": str(quote.review_id)},
    )
    return quote


async def quotes(session: AsyncSession, brand_id: UUID) -> Sequence[PraiseQuote]:
    return (
        await session.scalars(
            select(PraiseQuote)
            .where(PraiseQuote.brand_id == brand_id)
            .order_by(PraiseQuote.status, PraiseQuote.created_at.desc())
            .limit(200)
        )
    ).all()


async def candidates(session: AsyncSession, brand_id: UUID) -> Sequence[Review]:
    """Good reviews with words and no quote yet, newest first: the ones worth asking about."""
    made = select(PraiseQuote.review_id).where(PraiseQuote.brand_id == brand_id)
    return (
        await session.scalars(
            select(Review)
            .where(
                Review.brand_id == brand_id,
                Review.rating >= GOOD,
                Review.text != "",
                Review.id.not_in(made),
            )
            .order_by(Review.rating.desc(), Review.reviewed_at.desc())
            .limit(CANDIDATE_LIMIT)
        )
    ).all()


async def wall(session: AsyncSession, brand_id: UUID) -> Sequence[PraiseQuote]:
    """What the public wall shows: allowed quotes the business put on it, from real reviews
    only (demo reviews never leave the app)."""
    return (
        await session.scalars(
            select(PraiseQuote)
            .where(
                PraiseQuote.brand_id == brand_id,
                PraiseQuote.status == "allowed",
                PraiseQuote.on_wall.is_(True),
                PraiseQuote.data_realm == "live",
            )
            .order_by(PraiseQuote.rating.desc(), PraiseQuote.reviewed_at.desc())
            .limit(WALL_LIMIT)
        )
    ).all()
