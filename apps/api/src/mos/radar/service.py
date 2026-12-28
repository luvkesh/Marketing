"""Spark Radar: watch public accounts in the brand's field, find the videos that took off far
above that account's usual views, say what was different about them, keep the opening lines
worth reusing, and have the AI director plan the next seven videos on them.

Reading goes through ``mos.connectors.radar``. The demo realm reads the twin at once. A live
Instagram account is read in the connector worker (``read_live``) with the brand's own
connected Instagram account and its token (Business Discovery): ``read`` only asks for it
(``radar.read_requested``) and ``read_asked_at`` shows it is under way. A live account needs
the brand's Instagram connected (422 ``no_read_connector`` otherwise); YouTube has no live
reader. Every number is the platform's or worked out in code
(``mos.radar.spark``): nothing here asks a model to judge a video. Planning the seven videos
hands the person's chosen opening lines to the video maker's AI director, which is the
director's own agent with its own evals.
"""

from datetime import UTC, datetime, timedelta
from typing import Final, Literal, cast
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.competitors.models import CompetitorWatch
from mos.connectors.radar import TEXT_KEPT_DAYS, AccountVideos, DiscoveryConnector, video_reader
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import Account, Connector
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import video_director
from mos.creative.video_maker_models import VideoProject
from mos.creators.models import Creator
from mos.creators.service import clean_handle
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox
from mos.radar import spark
from mos.radar.models import MAX_ACCOUNTS, MAX_HOOK, RadarAccount, RadarHook, RadarVideo

NAME: Final = "Spark Radar"
WEEK: Final = 7
LIVE_NEEDS: Final = (
    "To watch real accounts, connect the brand's Instagram business account under Connected"
    ' accounts. Until then, tick "Use test data" to try it out.'
)
NOT_READABLE: Final = (
    "The platform returns nothing for this account (not a professional account, or age-gated)."
)
YOUTUBE_LIVE: Final = (
    "Real YouTube channels cannot be read yet: YouTube's rules need an agreement we have not"
    ' signed. Tick "Use test data" to try it out.'
)
REFUSED: Final = (
    "Instagram would not show this account. It may not be a business or creator account, or"
    " the brand's Instagram sign-in may be missing a permission."
)
EXPIRED: Final = "The brand's Instagram sign-in expired. Reconnect it under Connected accounts."
GONE: Final = "The brand's Instagram account is no longer connected. Connect it to read again."
READ_REQUESTED: Final = "radar.read_requested"
# A worker read that has not finished after this long is taken as lost: it may be asked again.
READ_STALE: Final = timedelta(hours=1)
Platform = Literal["instagram", "youtube"]
Realm = Literal["live", "demo"]


class RadarWatchIn(BaseModel):
    platform: Platform
    handle: str = Field(min_length=1, max_length=31)
    realm: Realm = "live"


class RadarHookIn(BaseModel):
    text: str = Field(min_length=3, max_length=MAX_HOOK)
    video_id: UUID | None = None


FormatId = Literal["shorts", "reel", "post", "square"]


def _two_cuts() -> list[FormatId]:
    return ["shorts", "reel"]


class RadarWeekIn(BaseModel):
    hook_ids: list[UUID] = Field(min_length=1, max_length=WEEK)
    topic: str = Field(min_length=3, max_length=200, description="What the videos are about.")
    target_seconds: int = Field(default=20, ge=6, le=60)
    formats: list[FormatId] = Field(default_factory=_two_cuts, min_length=1, max_length=4)


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person runs Spark Radar")
    return ctx.user_id


async def _count(session: AsyncSession, brand_id: UUID) -> int:
    n = await session.scalar(
        select(func.count()).select_from(RadarAccount).where(RadarAccount.brand_id == brand_id)
    )
    return int(n or 0)


async def _keep_account(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    platform: str,
    handle: str,
    source: str,
    realm: str,
) -> RadarAccount | None:
    """Keeps an account once per brand, platform and handle; None when already kept."""
    row_id = uuid7()
    inserted = await session.scalar(
        insert(RadarAccount)
        .values(
            id=row_id,
            organization_id=ctx.org_id,
            brand_id=brand_id,
            platform=platform,
            handle=handle,
            display_name=handle,
            source=source,
            status="active",
            reads=0,
            created_by=ctx.user_id,
            data_realm=realm,
        )
        .on_conflict_do_nothing(index_elements=["brand_id", "platform", "handle"])
        .returning(RadarAccount.id)
    )
    if inserted is None:
        return None
    row = await session.get(RadarAccount, row_id)
    assert row is not None  # noqa: S101 (just inserted)
    return row


async def watch(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: RadarWatchIn
) -> RadarAccount:
    """Adds an account to watch and reads its videos at once."""
    _person(ctx)
    handle = clean_handle(body.handle)
    if video_reader(body.realm) is None:
        await _can_read_live(session, brand_id, body.platform)
    if await _count(session, brand_id) >= MAX_ACCOUNTS:
        raise ProblemError(409, "too_many_accounts", f"watch at most {MAX_ACCOUNTS} accounts")
    row = await _keep_account(session, ctx, brand_id, body.platform, handle, "person", body.realm)
    if row is None:
        raise ProblemError(409, "account_watched", "this account is already watched")
    await audit.record(
        session,
        ctx,
        "radar.account_added",
        "radar_account",
        row.id,
        {"platform": row.platform, "handle": row.handle, "source": row.source},
    )
    return await read(session, ctx, brand_id, row.id)


async def watch_from_lists(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID
) -> list[RadarAccount]:
    """Watches the brand's creators (all but dismissed ones) and its competitors' Instagram
    accounts, once each. Returns the accounts added; none is read yet."""
    _person(ctx)
    wanted: list[tuple[str, str, str, str]] = []
    creators = await session.execute(
        select(Creator.platform, Creator.handle, Creator.data_realm).where(
            Creator.brand_id == brand_id, Creator.status != "dismissed"
        )
    )
    wanted += [(p, h, "creator", r) for p, h, r in creators]
    rivals = await session.execute(
        select(CompetitorWatch.target, CompetitorWatch.data_realm).where(
            CompetitorWatch.brand_id == brand_id,
            CompetitorWatch.kind == "instagram",
            CompetitorWatch.status == "active",
        )
    )
    wanted += [
        ("instagram", t.strip().removeprefix("@").lower(), "competitor", r) for t, r in rivals
    ]
    room = MAX_ACCOUNTS - await _count(session, brand_id)
    added: list[RadarAccount] = []
    for platform, handle, source, realm in wanted:
        if len(added) >= room:
            break
        if realm not in ("live", "demo"):
            continue
        row = await _keep_account(session, ctx, brand_id, platform, handle, source, realm)
        if row is not None:
            added.append(row)
    await audit.record(
        session,
        ctx,
        "radar.accounts_from_lists",
        "brand",
        brand_id,
        {"added": [str(r.id) for r in added]},
    )
    return added


async def account(session: AsyncSession, brand_id: UUID, account_id: UUID) -> RadarAccount:
    row = await session.get(RadarAccount, account_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("radar_account")
    return row


async def accounts(session: AsyncSession, brand_id: UUID) -> list[RadarAccount]:
    rows = await session.scalars(
        select(RadarAccount)
        .where(RadarAccount.brand_id == brand_id)
        .order_by(RadarAccount.created_at, RadarAccount.id)
    )
    return list(rows)


async def forget_old_text(session: AsyncSession, brand_id: UUID, now: datetime) -> int:
    """Deletes videos whose text the platform asks to refresh, once older than it allows."""
    gone = 0
    for platform, days in TEXT_KEPT_DAYS.items():
        result = await session.execute(
            delete(RadarVideo).where(
                RadarVideo.brand_id == brand_id,
                RadarVideo.platform == platform,
                RadarVideo.read_at < now - timedelta(days=days),
            )
        )
        gone += int(getattr(result, "rowcount", 0) or 0)
    return gone


def _https(url: str | None) -> str | None:
    """A platform's picture address, kept only when it is https and fits the column."""
    return url if url and url.startswith("https://") and len(url) <= 2000 else None


async def videos_of(
    session: AsyncSession, brand_id: UUID, account_id: UUID
) -> tuple[RadarAccount, list[RadarVideo]]:
    """Every kept video of one account, newest first, standouts or not."""
    row = await account(session, brand_id, account_id)
    found = await session.scalars(
        select(RadarVideo)
        .where(RadarVideo.account_id == row.id)
        .order_by(RadarVideo.posted_at.desc(), RadarVideo.id)
    )
    return row, list(found)


def _seen(video: RadarVideo) -> spark.Seen:
    return spark.Seen(
        key=video.external_id,
        opening=video.opening_line,
        kind=video.kind,
        seconds=video.duration_seconds,
        posted_at=video.posted_at,
        views=video.views,
        comments=video.comments,
    )


def _score(videos: list[RadarVideo], now: datetime) -> None:
    seen = [_seen(v) for v in videos]
    for i, video in enumerate(videos):
        others = seen[:i] + seen[i + 1 :]
        value, base, reason = spark.lift(seen[i], others, now)
        video.lift, video.baseline_views, video.lift_reason = value, base, reason
        video.lift_rule = spark.LIFT_RULE
        video.standout = value is not None and value >= spark.STANDOUT_LIFT
        video.why = spark.why(seen[i], others) if video.standout else []


async def _store(
    session: AsyncSession, row: RadarAccount, reading: AccountVideos, now: datetime
) -> None:
    kept = {
        v.external_id: v
        for v in await session.scalars(select(RadarVideo).where(RadarVideo.account_id == row.id))
    }
    for v in reading.videos:
        video = kept.get(v.external_id)
        if video is None:
            video = RadarVideo(
                id=uuid7(),
                organization_id=row.organization_id,
                brand_id=row.brand_id,
                account_id=row.id,
                platform=row.platform,
                external_id=v.external_id[:100],
                status="new",
                data_realm=row.data_realm,
                lift_rule=spark.LIFT_RULE,
                why=[],
            )
            session.add(video)
            kept[v.external_id] = video
        video.permalink = v.permalink[:500] if v.permalink else None
        video.thumbnail_url = _https(v.thumbnail_url)
        video.opening_line = spark.opening_line(v.caption)[:200]
        video.kind = v.kind
        video.duration_seconds = v.duration_seconds
        video.posted_at = v.posted_at
        video.views, video.likes, video.comments = v.views, v.likes, v.comments
        video.read_at = now
    _score(sorted(kept.values(), key=lambda x: (x.posted_at, x.external_id)), now)
    await session.flush()


async def instagram_of(session: AsyncSession, brand_id: UUID) -> IntegrationAccount | None:
    """The brand's own connected live Instagram account, which reads others' videos."""
    found: IntegrationAccount | None = await session.scalar(
        select(IntegrationAccount)
        .where(
            IntegrationAccount.brand_id == brand_id,
            IntegrationAccount.platform == "instagram",
            IntegrationAccount.status == "connected",
            IntegrationAccount.data_realm == "live",
        )
        .order_by(IntegrationAccount.connected_at.desc(), IntegrationAccount.id)
        .limit(1)
    )
    return found


async def _can_read_live(session: AsyncSession, brand_id: UUID, platform: str) -> None:
    if platform != "instagram":
        raise ProblemError(422, "no_read_connector", YOUTUBE_LIVE)
    if await instagram_of(session, brand_id) is None:
        raise ProblemError(422, "no_read_connector", LIVE_NEEDS)


async def _keep_reading(
    session: AsyncSession,
    ctx: OrgContext,
    row: RadarAccount,
    reading: AccountVideos | None,
    now: datetime,
) -> RadarAccount:
    """Keeps what one read found: the account's name and followers and every video with its
    lift worked out afresh (``NOT_READABLE`` when the platform returned nothing)."""
    await forget_old_text(session, row.brand_id, now)
    row.reads += 1
    row.read_at = now
    row.read_asked_at = None
    if reading is None:
        row.read_problem = NOT_READABLE
    else:
        row.read_problem = None
        row.display_name = reading.display_name[:200] or row.handle
        row.followers = reading.followers
        await _store(session, row, reading, now)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "radar.account_read",
        "radar_account",
        row.id,
        {"videos": 0 if reading is None else len(reading.videos), "readable": reading is not None},
    )
    return row


async def read(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, account_id: UUID
) -> RadarAccount:
    """Reads the account's public videos again and works out every lift afresh. A demo
    account is read at once; a live one is asked of the connector worker (``read_live``),
    once at a time."""
    _person(ctx)
    row = await account(session, brand_id, account_id)
    now = datetime.now(UTC)
    reader = video_reader(row.data_realm)
    if reader is not None:
        return await _keep_reading(
            session, ctx, row, await reader.videos(row.platform, row.handle, row.reads), now
        )
    await _can_read_live(session, brand_id, row.platform)
    if row.read_asked_at is not None and now - row.read_asked_at < READ_STALE:
        return row  # a read is under way
    row.read_asked_at = now
    await session.flush()
    data = {"brand_id": str(brand_id), "platform": row.platform}
    await audit.record(session, ctx, READ_REQUESTED, "radar_account", row.id, data)
    await outbox.emit(
        session, ctx, READ_REQUESTED, "radar_account", row.id, data, brand_id=brand_id
    )
    return row


# Problems worth another attempt by the worker; anything else is kept as the read's problem.
_RETRY: Final = {"rate_limited", "platform_unavailable"}
_PROBLEMS: Final = {"integration_expired": EXPIRED, "integration_not_connected": GONE}


async def read_live(
    session: AsyncSession,
    ctx: OrgContext,
    account_id: UUID,
    credentials: CredentialAccess | None,
    *,
    limiter: RateLimiter | None = None,
) -> RadarAccount | None:
    """The connector worker's read of a live account asked by ``read``: Business Discovery
    through the brand's own Instagram account, with its token for this call only. A refusal
    is kept as the account's problem, in words; a rate limit or an unreachable platform is
    raised for the worker to try again. None when there was nothing to read (no longer
    asked, paused, or forgotten)."""
    row = await session.get(RadarAccount, account_id, with_for_update=True)
    if row is None or row.read_asked_at is None or row.data_realm != "live":
        return None
    own = await instagram_of(session, row.brand_id)
    if row.platform != "instagram" or own is None:
        row.read_asked_at = None
        row.read_problem = YOUTUBE_LIVE if row.platform != "instagram" else GONE
        await session.flush()
        return row

    async def discovering(connector: Connector, acct: Account) -> AccountVideos | None:
        return await cast("DiscoveryConnector", connector).discover(acct, row.handle, row.reads)

    try:
        reading = await integrations.read(
            session, ctx, own, discovering, limiter=limiter, credentials=credentials
        )
    except ProblemError as problem:
        if problem.code in _RETRY:
            raise
        row.read_asked_at = None
        row.read_problem = _PROBLEMS.get(problem.code, REFUSED)
        await session.flush()
        await audit.record(
            session, ctx, "radar.account_read_refused", "radar_account", row.id,
            {"code": problem.code},
        )  # fmt: skip
        return row
    return await _keep_reading(session, ctx, row, reading, datetime.now(UTC))


async def pause(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, account_id: UUID, paused: bool
) -> RadarAccount:
    _person(ctx)
    row = await account(session, brand_id, account_id)
    row.status = "paused" if paused else "active"
    await session.flush()
    await audit.record(
        session, ctx, "radar.account_paused" if paused else "radar.account_resumed",
        "radar_account", row.id, {},
    )  # fmt: skip
    return row


async def sparks(
    session: AsyncSession, brand_id: UUID, *, status: str | None, limit: int, offset: int
) -> list[tuple[RadarVideo, RadarAccount]]:
    """Standout videos of active accounts, the biggest lift first."""
    query = (
        select(RadarVideo, RadarAccount)
        .join(RadarAccount, RadarAccount.id == RadarVideo.account_id)
        .where(
            RadarVideo.brand_id == brand_id,
            RadarVideo.standout.is_(True),
            RadarAccount.status == "active",
        )
    )
    if status is not None:
        query = query.where(RadarVideo.status == status)
    else:
        query = query.where(RadarVideo.status != "dismissed")
    rows = await session.execute(
        query.order_by(RadarVideo.lift.desc(), RadarVideo.id).limit(limit).offset(offset)
    )
    return [(row[0], row[1]) for row in rows]


async def video(session: AsyncSession, brand_id: UUID, video_id: UUID) -> RadarVideo:
    row = await session.get(RadarVideo, video_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("radar_video")
    return row


async def decide(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, video_id: UUID, status: str
) -> RadarVideo:
    _person(ctx)
    row = await video(session, brand_id, video_id)
    row.status = status
    await session.flush()
    await audit.record(
        session, ctx, "radar.video_decided", "radar_video", row.id, {"status": status}
    )
    return row


async def save_hook(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: RadarHookIn
) -> RadarHook:
    """Keeps an opening line to build on: the person's words, often a standout's opening."""
    person = _person(ctx)
    text = " ".join(body.text.split())
    if len(text) < 3:
        raise ProblemError(422, "validation_failed", "an opening line has at least 3 characters")
    came_from = "Written by you"
    if body.video_id is not None:
        source = await video(session, brand_id, body.video_id)
        owner = await account(session, brand_id, source.account_id)
        came_from = f"@{owner.handle} on {owner.platform.title()}"
        source.status = "kept"
    shape = spark.pattern(text)
    row_id = uuid7()
    inserted = await session.scalar(
        insert(RadarHook)
        .values(
            id=row_id,
            organization_id=ctx.org_id,
            brand_id=brand_id,
            text=text,
            pattern=shape if len(shape) <= MAX_HOOK else text,
            pattern_rule=spark.PATTERN_RULE,
            video_id=body.video_id,
            came_from=came_from[:200],
            uses=0,
            created_by=person,
        )
        .on_conflict_do_nothing(index_elements=["brand_id", "text"])
        .returning(RadarHook.id)
    )
    if inserted is None:
        raise ProblemError(409, "hook_saved", "this opening line is already saved")
    row = await session.get(RadarHook, row_id)
    assert row is not None  # noqa: S101 (just inserted)
    await audit.record(
        session, ctx, "radar.hook_saved", "radar_hook", row.id, {"video_id": str(body.video_id)}
    )
    return row


async def hooks(session: AsyncSession, brand_id: UUID) -> list[RadarHook]:
    rows = await session.scalars(
        select(RadarHook)
        .where(RadarHook.brand_id == brand_id)
        .order_by(RadarHook.created_at.desc(), RadarHook.id)
    )
    return list(rows)


async def delete_hook(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, hook_id: UUID
) -> None:
    _person(ctx)
    row = await session.get(RadarHook, hook_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("radar_hook")
    await session.delete(row)
    await session.flush()
    await audit.record(session, ctx, "radar.hook_deleted", "radar_hook", hook_id, {})


async def plan_week(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: RadarWeekIn
) -> list[VideoProject]:
    """Seven new videos for the AI director to plan, each opening on one of the chosen lines
    in turn. 409 ``director_unavailable`` when the director is not switched on."""
    _person(ctx)
    chosen: list[RadarHook] = []
    for hook_id in dict.fromkeys(body.hook_ids):
        row = await session.get(RadarHook, hook_id, with_for_update=True)
        if row is None or row.brand_id != brand_id:
            raise not_found("radar_hook")
        chosen.append(row)
    topic = " ".join(body.topic.split())
    made: list[VideoProject] = []
    for day in range(WEEK):
        hook = chosen[day % len(chosen)]
        project = await video_director.request(
            session,
            ctx,
            brand_id,
            title=f"{NAME} {day + 1} of {WEEK}: {hook.text}"[:200],
            idea=topic,
            target_seconds=body.target_seconds,
            formats=list(body.formats),
            hook_words=hook.text,
        )
        hook.uses += 1
        made.append(project)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "radar.week_planned",
        "brand",
        brand_id,
        {"hooks": [str(h.id) for h in chosen], "projects": [str(p.id) for p in made]},
    )
    return made
