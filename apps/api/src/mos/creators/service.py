"""Influencer finder (growth backlog EG.4, G.4.1 and G.4.2).

A person finds creators for a brand: by searching a platform's creator directory with
keywords (Instagram's Creator Marketplace, once Meta's app review grants it), or by adding
a public handle. Each creator's public counts are read again on request; nothing is
scraped. A live brand has no reader until it connects an account with that access (422
``no_read_connector``); the demo realm reads the twin.

Engagement is computed in code: likes and comments per post over followers, in percent.
A missing count makes it unavailable with the reason, never 0. The fit (``creator-fit@1``,
0 to 100) adds what is known: topic overlap with what the brand looks for (50), engagement
(30: at least 3 % full, at least 1 % half) and an audience in one of the brand's markets
(20, where the platform reports a country). Parts that are unknown are left out of both
the score and its maximum, and listed with the reason; nothing is known gives no score.

Outreach is a message drafted in code (``creator-outreach@1``) for a person to send from
their own account: the product never sends one. It says the post must carry an ASCI label
(``mos.creators.labels.LABELS``). The person marks it sent once they sent it.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.catalog.models import Market
from mos.connectors.creators import CreatorReading, creator_reader
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creators.models import MAX_MESSAGE, MAX_TOPICS, Creator, CreatorOutreach
from mos.tenancy.models import Brand

FIT_RULE: Final = "creator-fit@1"
OUTREACH_RULE: Final = "creator-outreach@1"
MAX_SEARCH: Final = 20
TOPIC_POINTS: Final = 50
ENGAGEMENT_POINTS: Final = 30
COUNTRY_POINTS: Final = 20
GOOD_ENGAGEMENT: Final = Decimal(3)
FAIR_ENGAGEMENT: Final = Decimal(1)
# Handles are at most 30 characters on both platforms (checked 2026-12-22): YouTube "is
# between 3-30 characters" (https://support.google.com/youtube/answer/11585688); Instagram
# usernames are at most 30 (its sign-up and Edit profile forms refuse longer ones; summary at
# https://bitly.com/blog/instagram-character-limit/). TikTok, if added, allows 24. A longer
# handle can never match an account, so it is refused rather than looked up.
MAX_HANDLE: Final = 30
_HANDLE: Final = re.compile(rf"^[a-z0-9._-]{{1,{MAX_HANDLE}}}$")
# Plain words for the person; the platform detail (Business Discovery, Creator Marketplace
# review, YouTube Data API key) is in docs/integrations and the connector README.
LIVE_NEEDS: Final = (
    "To search for real creators, connect the brand's Instagram business account (or add"
    ' YouTube) under Connected accounts. Until then, tick "Use test data" to try it out.'
)
LIVE_READ_NEEDS: Final = (
    "To read a real creator's counts, connect the brand's Instagram business account (or add"
    ' YouTube) under Connected accounts. Until then, tick "Use test data" to try it out.'
)
Platform = Literal["instagram", "youtube"]


class AddIn(BaseModel):
    platform: Platform
    # "@" and spaces around the handle are allowed; clean_handle checks the handle itself.
    handle: str = Field(min_length=1, max_length=MAX_HANDLE + 10)
    topics: list[str] = Field(default_factory=list, max_length=MAX_TOPICS)
    found_by: Literal["person", "tagged"] = "person"
    realm: Literal["live", "demo"] = "live"


class SearchIn(BaseModel):
    platform: Platform = "instagram"
    keywords: list[str] = Field(min_length=1, max_length=MAX_TOPICS)
    limit: int = Field(default=10, ge=1, le=MAX_SEARCH)
    realm: Literal["live", "demo"] = "live"


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person looks for creators")
    return ctx.user_id


def clean_handle(raw: str) -> str:
    handle = raw.strip().removeprefix("@").lower()
    if not _HANDLE.match(handle):
        raise ProblemError(
            422,
            "invalid_handle",
            f"a handle is at most {MAX_HANDLE} letters, digits, dots, dashes and underscores",
        )
    return handle


def clean_topics(raw: list[str]) -> list[str]:
    out = [" ".join(t.lower().split())[:60] for t in raw]
    return list(dict.fromkeys(t for t in out if t))[:MAX_TOPICS]


def engagement(
    reading_followers: int | None, likes: int | None, comments: int | None
) -> tuple[Decimal | None, str | None]:
    """Likes and comments per post over followers, in percent, or None with the reason."""
    if reading_followers is None or likes is None or comments is None:
        return None, "The platform returned no follower or post counts."
    if reading_followers == 0:
        return None, "The account has no followers to divide by."
    rate = Decimal(likes + comments) / Decimal(reading_followers) * 100
    return rate.quantize(Decimal("0.0001")), None


def _topic_in(wanted: str, theirs: str) -> bool:
    """A topic the brand wants is one of the creator's when it is the creator's topic, or
    stands in it as whole words ("travel" in "budget travel"); "art" is not in "party", and
    a creator's plain "travel" does not make them a "heritage travel" creator."""
    words = [re.escape(w) for w in wanted.lower().split()]
    if not words:
        return False
    return re.search(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", theirs.lower()) is not None


def fit(
    wanted: list[str],
    creator_topics: list[str],
    rate: Decimal | None,
    rate_reason: str | None,
    country: str | None,
    markets: list[str],
) -> tuple[int | None, dict[str, Any]]:
    """The fit score and its parts (see the module docstring)."""
    parts: dict[str, Any] = {"rule": FIT_RULE}
    got, most = 0, 0
    if wanted:
        own = [t.lower() for t in creator_topics]
        shared = [t for t in wanted if any(_topic_in(t, o) for o in own)]
        points = round(TOPIC_POINTS * len(shared) / len(wanted))
        parts["topics"] = {"points": points, "of": TOPIC_POINTS, "shared": shared}
        got, most = got + points, most + TOPIC_POINTS
    else:
        parts["topics"] = {"points": None, "reason": "No topics given to compare."}
    if rate is not None:
        points = (
            ENGAGEMENT_POINTS
            if rate >= GOOD_ENGAGEMENT
            else ENGAGEMENT_POINTS // 2
            if rate >= FAIR_ENGAGEMENT
            else 0
        )
        parts["engagement"] = {"points": points, "of": ENGAGEMENT_POINTS, "rate": str(rate)}
        got, most = got + points, most + ENGAGEMENT_POINTS
    else:
        parts["engagement"] = {"points": None, "reason": rate_reason}
    if country is not None and markets:
        points = COUNTRY_POINTS if country in markets else 0
        parts["country"] = {"points": points, "of": COUNTRY_POINTS, "country": country}
        got, most = got + points, most + COUNTRY_POINTS
    else:
        parts["country"] = {
            "points": None,
            "reason": "The platform reports no audience country."
            if country is None
            else "The brand has no markets listed under Products.",
        }
    if most == 0:
        return None, parts
    return round(100 * got / most), parts


async def _markets(session: AsyncSession, brand_id: UUID) -> list[str]:
    rows = await session.scalars(
        select(Market.country).where(Market.brand_id == brand_id, Market.status == "active")
    )
    return sorted(set(rows))


def _apply(row: Creator, reading: CreatorReading, markets: list[str]) -> None:
    rate, reason = engagement(reading.followers, reading.avg_likes, reading.avg_comments)
    row.display_name = reading.display_name[:200]
    row.bio = reading.bio[:1000]
    row.creator_topics = [t[:60] for t in reading.topics][:MAX_TOPICS]
    row.followers = reading.followers
    row.media_count = reading.media_count
    row.avg_likes = reading.avg_likes
    row.avg_comments = reading.avg_comments
    row.audience_country = reading.audience_country
    row.read_at = datetime.now(UTC)
    row.engagement_rate = rate
    row.fit_score, detail = fit(
        list(row.topics), list(row.creator_topics), rate, reason, reading.audience_country, markets
    )
    row.fit_rule = FIT_RULE
    row.fit_detail = detail | ({"engagement_reason": reason} if reason else {})


def _reader(realm: str, needs: str = LIVE_READ_NEEDS) -> Any:
    """The realm's reader; ``needs`` says what a live brand must connect for this step."""
    reader = creator_reader(realm)
    if reader is None:
        raise ProblemError(422, "no_read_connector", needs)
    return reader


async def _keep(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    platform: str,
    reading: CreatorReading,
    topics: list[str],
    found_by: str,
    realm: str,
    markets: list[str],
) -> Creator | None:
    """Keeps a creator once per brand, platform and handle; None when already kept."""
    row_id = uuid7()
    inserted = await session.scalar(
        insert(Creator)
        .values(
            id=row_id,
            organization_id=ctx.org_id,
            brand_id=brand_id,
            platform=platform,
            handle=reading.handle,
            display_name=reading.display_name[:200],
            bio="",
            found_by=found_by,
            topics=topics,
            creator_topics=[],
            fit_rule=FIT_RULE,
            fit_detail={},
            status="new",
            created_by=ctx.user_id,
            data_realm=realm,
        )
        .on_conflict_do_nothing(index_elements=["brand_id", "platform", "handle"])
        .returning(Creator.id)
    )
    if inserted is None:
        return None
    row = await session.get(Creator, row_id)
    assert row is not None  # noqa: S101 (just inserted)
    _apply(row, reading, markets)
    await session.flush()
    return row


async def add(session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: AddIn) -> Creator:
    _person(ctx)
    handle = clean_handle(body.handle)
    reader = _reader(body.realm)
    reading = await reader.profile(body.platform, handle)
    if reading is None:
        raise ProblemError(
            404,
            "creator_not_readable",
            "the platform returns nothing for this account (not a professional account, or"
            " age-gated)",
        )
    row = await _keep(
        session,
        ctx,
        brand_id,
        body.platform,
        reading,
        clean_topics(body.topics),
        body.found_by,
        body.realm,
        await _markets(session, brand_id),
    )
    if row is None:
        raise ProblemError(409, "creator_exists", "this creator is already on the list")
    await audit.record(
        session,
        ctx,
        "creator.added",
        "creator",
        row.id,
        {"platform": row.platform, "handle": row.handle, "found_by": row.found_by},
    )
    return row


async def search(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: SearchIn
) -> list[Creator]:
    """Searches the platform's creator directory; new creators are kept, ones already on
    the list are left as they are. Returns the new ones, best fit first."""
    _person(ctx)
    keywords = clean_topics(body.keywords)
    if not keywords:
        raise ProblemError(422, "validation_failed", "give at least one keyword")
    reader = _reader(body.realm, LIVE_NEEDS)
    markets = await _markets(session, brand_id)
    found: list[Creator] = []
    for reading in await reader.search(body.platform, tuple(keywords), body.limit):
        row = await _keep(
            session, ctx, brand_id, body.platform, reading, keywords, "search", body.realm, markets
        )
        if row is not None:
            found.append(row)
    await audit.record(
        session,
        ctx,
        "creator.searched",
        "brand",
        brand_id,
        {"platform": body.platform, "keywords": keywords, "new": [str(r.id) for r in found]},
    )
    return sorted(found, key=lambda r: (-(r.fit_score or -1), r.handle))


async def get(session: AsyncSession, brand_id: UUID, creator_id: UUID) -> Creator:
    row = await session.get(Creator, creator_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("creator")
    return row


def _rescored(session: AsyncSession, row: Creator, markets: list[str]) -> Creator:
    """The creator as read, with its fit worked out again against the brand's markets now
    (a market added under Products counts at once). Detached, so nothing is written."""
    session.expunge(row)
    detail = dict(row.fit_detail or {})
    if not detail:
        return row
    reason = detail.get("engagement_reason")
    row.fit_score, fresh = fit(
        list(row.topics),
        list(row.creator_topics),
        row.engagement_rate,
        reason if isinstance(reason, str) else None,
        row.audience_country,
        markets,
    )
    row.fit_detail = fresh | ({"engagement_reason": reason} if reason else {})
    return row


async def current(session: AsyncSession, brand_id: UUID, creator_id: UUID) -> Creator:
    """One creator for reading, its fit against the brand's markets now."""
    row = await get(session, brand_id, creator_id)
    return _rescored(session, row, await _markets(session, brand_id))


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    status: str | None,
    *,
    limit: int = 500,
    offset: int = 0,
) -> list[Creator]:
    """Best fit first, one page at a time."""
    q = select(Creator).where(Creator.brand_id == brand_id)
    if status:
        q = q.where(Creator.status == status)
    rows = await session.scalars(
        q.order_by(Creator.fit_score.desc().nulls_last(), Creator.handle, Creator.id)
        .limit(limit)
        .offset(offset)
    )
    markets = await _markets(session, brand_id)
    found = [_rescored(session, r, markets) for r in rows]
    return sorted(found, key=lambda r: (r.fit_score is None, -(r.fit_score or 0), r.handle))


async def counted(session: AsyncSession, brand_id: UUID, status: str | None) -> int:
    """How many creators ``listed`` pages through."""
    q = select(func.count()).select_from(Creator).where(Creator.brand_id == brand_id)
    if status:
        q = q.where(Creator.status == status)
    return int(await session.scalar(q) or 0)


async def refresh(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, creator_id: UUID
) -> Creator:
    _person(ctx)
    row = await session.get(Creator, creator_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("creator")
    reading = await _reader(row.data_realm).profile(row.platform, row.handle)
    if reading is None:
        raise ProblemError(404, "creator_not_readable", "the platform returns nothing for it now")
    _apply(row, reading, await _markets(session, brand_id))
    await session.flush()
    await audit.record(
        session, ctx, "creator.read", "creator", row.id, {"fit_score": row.fit_score}
    )
    return row


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    creator_id: UUID,
    status: str,
    note: str | None,
) -> Creator:
    _person(ctx)
    if status not in ("new", "shortlisted", "dismissed"):
        raise ProblemError(422, "validation_failed", "shortlist, dismiss or reopen a creator")
    row = await session.get(Creator, creator_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("creator")
    before = row.status
    if status == "new":
        # A creator who was sent a message stays contacted when reopened.
        sent = await session.scalar(
            select(CreatorOutreach.id).where(
                CreatorOutreach.creator_id == row.id, CreatorOutreach.status == "sent"
            )
        )
        if sent is not None:
            status = "contacted"
    row.status = status
    row.note = note
    await session.flush()
    await audit.record(session, ctx, f"creator.{status}", "creator", row.id, {"from": before})
    return row


# --- outreach -------------------------------------------------------------------------------


def draft_text(brand: str, creator: Creator) -> str:
    """The outreach message, written in code (``creator-outreach@1``)."""
    # The brand's own topics first, then the creator's profile topics; with neither, the
    # sentence leaves the topic out rather than saying something empty.
    topics = list(creator.topics) or list(creator.creator_topics)
    about = f" about {', '.join(topics[:3])}" if topics else ""
    return (
        f"Hi {creator.display_name}, I'm writing from {brand}. We like your posts{about}"
        " and would like to talk about a paid collaboration. If we work together,"
        ' the post needs a clear label at its start, such as "Advertisement" or'
        ' "Collaboration", as India\'s ASCI guidelines ask. Would you be open to a short'
        " call this week?"
    )[:MAX_MESSAGE]


async def draft(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, creator_id: UUID
) -> CreatorOutreach:
    user = _person(ctx)
    creator = await session.get(Creator, creator_id, with_for_update=True)
    if creator is None or creator.brand_id != brand_id:
        raise not_found("creator")
    if creator.status == "dismissed":
        raise ProblemError(409, "creator_dismissed", "reopen the creator before writing to them")
    # One open message per creator: pressed twice (or in two tabs), the same draft.
    open_ = await session.scalar(
        select(CreatorOutreach)
        .where(CreatorOutreach.creator_id == creator.id, CreatorOutreach.status == "draft")
        .order_by(CreatorOutreach.created_at, CreatorOutreach.id)
        .limit(1)
    )
    if open_ is not None:
        return open_
    brand = await session.get(Brand, brand_id)
    assert brand is not None  # noqa: S101 (scoped by the route)
    row = CreatorOutreach(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        creator_id=creator.id,
        message=draft_text(brand.name, creator),
        rule=OUTREACH_RULE,
        label="Advertisement",
        status="draft",
        created_by=user,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creator.outreach_drafted",
        "creator_outreach",
        row.id,
        {"creator_id": str(creator.id)},
    )
    return row


async def outreach_of(
    session: AsyncSession, brand_id: UUID, creator_id: UUID | None
) -> list[CreatorOutreach]:
    q = select(CreatorOutreach).where(CreatorOutreach.brand_id == brand_id)
    if creator_id is not None:
        q = q.where(CreatorOutreach.creator_id == creator_id)
    return list(await session.scalars(q.order_by(CreatorOutreach.created_at.desc()).limit(500)))


async def change_outreach(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    outreach_id: UUID,
    *,
    message: str | None,
    status: Literal["draft", "sent", "dismissed"] | None,
) -> CreatorOutreach:
    """A person edits a draft, marks it sent (they sent it themselves) or dismisses it."""
    user = _person(ctx)
    row = await session.get(CreatorOutreach, outreach_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("outreach")
    if row.status != "draft":
        raise ProblemError(409, "already_decided", f"this message is {row.status}")
    if message is not None:
        text = message.strip()
        if not 1 <= len(text) <= MAX_MESSAGE:
            raise ProblemError(
                422, "validation_failed", f"a message is 1 to {MAX_MESSAGE} characters"
            )
        row.message = text
        row.edited_by = user
    if status == "sent":
        row.status, row.sent_by, row.sent_at = "sent", user, datetime.now(UTC)
        creator = await session.get(Creator, row.creator_id, with_for_update=True)
        if creator is not None and creator.status in ("new", "shortlisted"):
            creator.status = "contacted"
        # Any other open draft to the same creator is left over: one message was sent.
        leftover = await session.scalars(
            select(CreatorOutreach).where(
                CreatorOutreach.creator_id == row.creator_id,
                CreatorOutreach.status == "draft",
                CreatorOutreach.id != row.id,
            )
        )
        for other in leftover:
            other.status = "dismissed"
            await audit.record(
                session,
                ctx,
                "creator.outreach_dismissed",
                "creator_outreach",
                other.id,
                {"creator_id": str(row.creator_id), "superseded_by": str(row.id)},
            )
    elif status == "dismissed":
        row.status = "dismissed"
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"creator.outreach_{row.status}" if status else "creator.outreach_edited",
        "creator_outreach",
        row.id,
        {"creator_id": str(row.creator_id)},
    )
    return row
