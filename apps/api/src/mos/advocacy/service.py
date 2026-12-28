"""Team Megaphone (``mos.advocacy``): the team shares approved posts from its own accounts.

Taking part is each member's own choice: they join, and they can leave. Nothing is ever
posted for them and no account of theirs is connected: the app opens the platform's own
share screen (or the phone's share sheet) in their browser with the words and their link
filled in, and they post it, change it, or close it. So there is no Action Gateway action
here (no side effect leaves the product); the business's own posts still go through the
gateway when it publishes them.

Each member who asks for it gets their own tracked link per post (``mos.paylinks.links``,
placement ``staff``). Its clicks are counted as every tracked link's are, which is how the
business sees who brought in clicks; orders the business's systems report with the link's
UTM values (source ``staff``, content its code) are attributed like any other touchpoint.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.advocacy.models import (
    CHANNELS,
    MAX_MESSAGE,
    MAX_TITLE,
    ShareLink,
    ShareMember,
    SharePack,
    ShareTapDay,
)
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import ChannelAdaptation
from mos.iam.models import AppUser
from mos.paylinks import links
from mos.paylinks.models import TrackedLink, TrackedLinkClickDay
from mos.publishing.models import Publication

Channel = Literal[
    "whatsapp",
    "x",
    "threads",
    "telegram",
    "bluesky",
    "facebook",
    "linkedin",
    "instagram",
    "phone",
    "copy",
]
PackStatus = Literal["active", "closed"]
assert set(CHANNELS) == set(get_args(Channel))  # noqa: S101 - one list for the API and the DB

# Posts that went out and can be pointed at: the brand's verified post, or one a person
# posted and gave the address of.
POSTED: Final = ("published", "posted_by_person")
MAX_BOARD_DAYS: Final = 365


class PackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    adaptation_id: UUID = Field(description="An approved post (channel adaptation).")
    url: str = Field(
        min_length=12, max_length=2000, description="The business's own page, https://."
    )
    title: str | None = Field(
        default=None, max_length=MAX_TITLE, description="Defaults from the post's words."
    )
    message: str | None = Field(
        default=None,
        max_length=MAX_MESSAGE,
        description="Words suggested to the team; defaults to the post's own words.",
    )


class JoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    joined: bool


class TapIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Channel


def _words(copy: dict[str, object]) -> str:
    """The post's own words as one text: its text fields in order, then its hashtags."""
    texts: list[str] = []
    tags: list[str] = []
    for field, value in copy.items():
        if isinstance(value, str) and value.strip():
            texts.append(value.strip())
        elif isinstance(value, list) and field in ("hashtags", "tags"):
            tags.extend(f"#{str(v).lstrip('#')}" for v in value if str(v).strip())
    if tags:
        texts.append(" ".join(tags))
    return "\n\n".join(texts)[:MAX_MESSAGE].strip()


def _first_words(words: str, limit: int = 60) -> str:
    """The post's first line, cut at a word (with an ellipsis) when it is long."""
    line = _clean(words.split("\n", 1)[0], MAX_TITLE)
    if len(line) <= limit:
        return line
    cut = line[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}…"


def _clean(text: str, limit: int) -> str:
    cleaned = "".join(c for c in text if c in "\n\t" or (ord(c) >= 0x20 and ord(c) != 0x7F))
    return cleaned.strip()[:limit]


# --- joining --------------------------------------------------------------------------------


async def membership(session: AsyncSession, ctx: OrgContext) -> ShareMember | None:
    row: ShareMember | None = await session.scalar(
        select(ShareMember).where(
            ShareMember.organization_id == ctx.org_id, ShareMember.user_id == ctx.user_id
        )
    )
    return row


async def set_joined(
    session: AsyncSession, ctx: OrgContext, joined: bool, *, now: datetime
) -> ShareMember | None:
    """The member joins or leaves; only for themselves. The same answer again changes
    nothing. Leaving keeps their links working: posts they already made point at them."""
    row = await membership(session, ctx)
    if joined:
        if row is not None and row.status == "joined":
            return row
        if row is None:
            row = ShareMember(
                organization_id=ctx.org_id, user_id=ctx.user_id, status="joined", joined_at=now
            )
            session.add(row)
        else:
            row.status, row.joined_at, row.left_at = "joined", now, None
        event = "share_member.joined"
    else:
        if row is None or row.status == "left":
            return row
        row.status, row.left_at = "left", now
        event = "share_member.left"
    await session.flush()
    await audit.record(session, ctx, event, "share_member", ctx.user_id, {})
    return row


async def _must_have_joined(session: AsyncSession, ctx: OrgContext) -> None:
    row = await membership(session, ctx)
    if row is None or row.status != "joined":
        raise ProblemError(
            409, "not_joined", "join Team Megaphone first: sharing is each person's own choice"
        )


# --- packs ----------------------------------------------------------------------------------


async def create_pack(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: PackIn
) -> SharePack:
    """Offer one approved post to the team. 404 unknown post; 409 ``not_approved``,
    ``already_offered``; 422 ``invalid_url``."""
    post: ChannelAdaptation | None = await session.scalar(
        select(ChannelAdaptation).where(
            ChannelAdaptation.brand_id == brand_id, ChannelAdaptation.id == body.adaptation_id
        )
    )
    if post is None:
        raise not_found("post")
    if post.status != "approved":
        raise ProblemError(409, "not_approved", "only an approved post can go to the team")
    url = links.destination(body.url)
    words = _words(post.copy)
    message = _clean(body.message, MAX_MESSAGE) if body.message is not None else words
    title = _clean(body.title or "", MAX_TITLE) or _first_words(words)
    if not title:
        title = f"{post.channel} post"
    existing = await session.scalar(
        select(SharePack.id).where(SharePack.adaptation_id == post.id, SharePack.status == "active")
    )
    if existing is not None:
        raise ProblemError(409, "already_offered", "this post is already offered to the team")
    row = SharePack(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=post.id,
        title=title,
        message=message,
        url=url,
        status="active",
        data_realm=post.data_realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "share_pack.created",
        "share_pack",
        row.id,
        {"brand_id": str(brand_id), "adaptation_id": str(post.id), "url": url},
    )
    await session.refresh(row)
    return row


async def _pack(session: AsyncSession, brand_id: UUID, pack_id: UUID) -> SharePack:
    row: SharePack | None = await session.scalar(
        select(SharePack).where(SharePack.brand_id == brand_id, SharePack.id == pack_id)
    )
    if row is None:
        raise not_found("share pack")
    return row


async def close_pack(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, pack_id: UUID, *, now: datetime
) -> SharePack:
    """No longer offered; links already shared keep working. Again changes nothing."""
    row = await _pack(session, brand_id, pack_id)
    if row.status == "closed":
        return row
    row.status, row.closed_at, row.closed_by = "closed", now, ctx.user_id
    await session.flush()
    await audit.record(
        session, ctx, "share_pack.closed", "share_pack", row.id, {"brand_id": str(brand_id)}
    )
    await session.refresh(row)
    return row


@dataclass(frozen=True)
class PackView:
    pack: SharePack
    asset_version_ids: list[UUID]
    channel: str
    format: str
    post_url: str | None
    my_link: TrackedLink | None
    my_clicks: int
    my_taps: int
    team_clicks: int
    team_sharers: int


async def packs(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    status: PackStatus | None,
    limit: int,
    offset: int,
) -> list[PackView]:
    """Newest first, each with the asking member's own link and numbers, and the team's."""
    stmt = select(SharePack, ChannelAdaptation).join(
        ChannelAdaptation, ChannelAdaptation.id == SharePack.adaptation_id
    )
    stmt = stmt.where(SharePack.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(SharePack.status == status)
    rows = (
        await session.execute(
            stmt.order_by(SharePack.created_at.desc(), SharePack.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return await _views(session, ctx, [(p, a) for p, a in rows])


async def _views(
    session: AsyncSession, ctx: OrgContext, rows: list[tuple[SharePack, ChannelAdaptation]]
) -> list[PackView]:
    if not rows:
        return []
    ids = [p.id for p, _ in rows]
    adaptations = [a.id for _, a in rows]
    posted = await session.execute(
        select(Publication.adaptation_id, Publication.url)
        .where(
            Publication.adaptation_id.in_(adaptations),
            Publication.status.in_(POSTED),
            Publication.url.is_not(None),
        )
        .order_by(Publication.adaptation_id, Publication.published_at.desc().nulls_last())
    )
    post_url: dict[UUID, str] = {}
    for adaptation_id, url in posted:
        if url is not None:
            post_url.setdefault(adaptation_id, url)
    mine = {
        link.pack_id: tracked
        for link, tracked in (
            await session.execute(
                select(ShareLink, TrackedLink)
                .join(TrackedLink, TrackedLink.id == ShareLink.tracked_link_id)
                .where(ShareLink.pack_id.in_(ids), ShareLink.user_id == ctx.user_id)
            )
        ).all()
    }
    clicks = await session.execute(
        select(ShareLink.pack_id, ShareLink.user_id, func.sum(TrackedLinkClickDay.clicks))
        .join(TrackedLinkClickDay, TrackedLinkClickDay.link_id == ShareLink.tracked_link_id)
        .where(ShareLink.pack_id.in_(ids))
        .group_by(ShareLink.pack_id, ShareLink.user_id)
    )
    my_clicks: dict[UUID, int] = {}
    team_clicks: dict[UUID, int] = {}
    for pack_id, user_id, total in clicks:
        team_clicks[pack_id] = team_clicks.get(pack_id, 0) + int(total)
        if user_id == ctx.user_id:
            my_clicks[pack_id] = int(total)
    sharers = dict(
        (
            await session.execute(
                select(ShareLink.pack_id, func.count())
                .where(ShareLink.pack_id.in_(ids))
                .group_by(ShareLink.pack_id)
            )
        ).all()
    )
    my_taps = dict(
        (
            await session.execute(
                select(ShareTapDay.pack_id, func.sum(ShareTapDay.taps))
                .where(ShareTapDay.pack_id.in_(ids), ShareTapDay.user_id == ctx.user_id)
                .group_by(ShareTapDay.pack_id)
            )
        ).all()
    )
    return [
        PackView(
            pack=p,
            asset_version_ids=list(a.asset_version_ids),
            channel=a.channel,
            format=a.format,
            post_url=post_url.get(a.id),
            my_link=mine.get(p.id),
            my_clicks=my_clicks.get(p.id, 0),
            my_taps=int(my_taps.get(p.id, 0)),
            team_clicks=team_clicks.get(p.id, 0),
            team_sharers=int(sharers.get(p.id, 0)),
        )
        for p, a in rows
    ]


async def counted(session: AsyncSession, brand_id: UUID, *, status: PackStatus | None) -> int:
    stmt = select(func.count()).select_from(SharePack).where(SharePack.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(SharePack.status == status)
    return int(await session.scalar(stmt) or 0)


async def pack_view(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, pack_id: UUID
) -> PackView:
    rows = (
        await session.execute(
            select(SharePack, ChannelAdaptation)
            .join(ChannelAdaptation, ChannelAdaptation.id == SharePack.adaptation_id)
            .where(SharePack.brand_id == brand_id, SharePack.id == pack_id)
        )
    ).all()
    views = await _views(session, ctx, [(p, a) for p, a in rows])
    if not views:
        raise not_found("share pack")
    return views[0]


# --- a member's own link and shares -----------------------------------------------------------


async def my_link(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, pack_id: UUID, *, name: str
) -> TrackedLink:
    """The asking member's own link for this pack, made the first time. 409 ``not_joined``,
    ``pack_closed``."""
    pack = await _pack(session, brand_id, pack_id)
    await _must_have_joined(session, ctx)
    existing: TrackedLink | None = await session.scalar(
        select(TrackedLink)
        .join(ShareLink, ShareLink.tracked_link_id == TrackedLink.id)
        .where(ShareLink.pack_id == pack.id, ShareLink.user_id == ctx.user_id)
    )
    if existing is not None:
        return existing
    if pack.status != "active":
        raise ProblemError(409, "pack_closed", "this post is no longer offered to the team")
    # Serialize two first presses of the same member on the same pack.
    await session.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtextextended(f"share:{pack.id}:{ctx.user_id}", 0))
        )
    )
    again: TrackedLink | None = await session.scalar(
        select(TrackedLink)
        .join(ShareLink, ShareLink.tracked_link_id == TrackedLink.id)
        .where(ShareLink.pack_id == pack.id, ShareLink.user_id == ctx.user_id)
    )
    if again is not None:
        return again
    tracked = await links.create_for_person(
        session, ctx, brand_id, name=f"{name}: {pack.title}", url=pack.url
    )
    session.add(
        ShareLink(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            pack_id=pack.id,
            user_id=ctx.user_id,
            tracked_link_id=tracked.id,
        )
    )
    await session.flush()
    await audit.record(
        session,
        ctx,
        "share_link.created",
        "share_pack",
        pack.id,
        {"brand_id": str(brand_id), "tracked_link_id": str(tracked.id), "code": tracked.code},
    )
    return tracked


async def tap(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    pack_id: UUID,
    channel: Channel,
    *,
    now: datetime,
) -> None:
    """Counts one opening of a share screen (or a copy) by the asking member. A count only:
    it is not a post. 409 ``not_joined``, ``pack_closed``."""
    pack = await _pack(session, brand_id, pack_id)
    await _must_have_joined(session, ctx)
    if pack.status != "active":
        raise ProblemError(409, "pack_closed", "this post is no longer offered to the team")
    await session.execute(
        insert(ShareTapDay)
        .values(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            pack_id=pack.id,
            user_id=ctx.user_id,
            channel=channel,
            day=now.date(),
            taps=1,
        )
        .on_conflict_do_update(
            index_elements=["pack_id", "user_id", "channel", "day"],
            set_={"taps": ShareTapDay.taps + 1},
        )
    )


# --- who brought in clicks ----------------------------------------------------------------


@dataclass(frozen=True)
class BoardRow:
    user_id: UUID
    name: str
    links: int
    taps: int
    clicks: int
    joined: bool


@dataclass(frozen=True)
class Board:
    since: date
    until: date
    rows: list[BoardRow]
    total_clicks: int
    total_taps: int


async def board(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, today: date, days: int
) -> Board:
    """Per person who took a link: clicks on their links and share screens they opened in
    the last ``days`` days (UTC, today included), most clicks first. People who never took
    part are not listed: not sharing is never shown."""
    since = today - timedelta(days=days - 1)
    made = dict(
        (
            await session.execute(
                select(ShareLink.user_id, func.count())
                .where(ShareLink.brand_id == brand_id)
                .group_by(ShareLink.user_id)
            )
        ).all()
    )
    if not made:
        return Board(since, today, [], 0, 0)
    clicks = dict(
        (
            await session.execute(
                select(ShareLink.user_id, func.sum(TrackedLinkClickDay.clicks))
                .join(TrackedLinkClickDay, TrackedLinkClickDay.link_id == ShareLink.tracked_link_id)
                .where(
                    ShareLink.brand_id == brand_id,
                    TrackedLinkClickDay.day >= since,
                    TrackedLinkClickDay.day <= today,
                )
                .group_by(ShareLink.user_id)
            )
        ).all()
    )
    taps = dict(
        (
            await session.execute(
                select(ShareTapDay.user_id, func.sum(ShareTapDay.taps))
                .where(
                    ShareTapDay.brand_id == brand_id,
                    ShareTapDay.day >= since,
                    ShareTapDay.day <= today,
                )
                .group_by(ShareTapDay.user_id)
            )
        ).all()
    )
    people = (
        await session.execute(
            select(AppUser.id, AppUser.name, AppUser.email, ShareMember.status)
            .outerjoin(
                ShareMember,
                (ShareMember.user_id == AppUser.id) & (ShareMember.organization_id == ctx.org_id),
            )
            .where(AppUser.id.in_(list(made)))
        )
    ).all()
    rows = [
        BoardRow(
            user_id=uid,
            name=(name or "").strip() or email.split("@", 1)[0],
            links=int(made[uid]),
            taps=int(taps.get(uid, 0)),
            clicks=int(clicks.get(uid, 0)),
            joined=status == "joined",
        )
        for uid, name, email, status in people
    ]
    rows.sort(key=lambda r: (-r.clicks, -r.taps, r.name.lower(), str(r.user_id)))
    return Board(
        since,
        today,
        rows,
        sum(r.clicks for r in rows),
        sum(r.taps for r in rows),
    )
