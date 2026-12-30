"""Posts written ahead (owner 2026-12-30: "The user can approve individual posts, multiple
together, or even an entire month in one click").

An AI-team post started with ``ahead`` (``mos.creative.auto_posts``) is written to the end
before anyone is asked: the copywriter writes the main version while the brief waits for its
yes, and the social writer writes the channel post while the main version waits. Only a
version that passed every check is written from (a failed one waits for a person, as
before). Approving is unchanged: a person approves the brief, then the main version, then the
post, each only once the one before it is approved (``mos.creative.master`` and
``mos.creative.adaptations`` keep refusing otherwise), and never the person who wrote it
(CLAUDE.md constraint 12). Nothing here approves or publishes.

The AI also picks the pictures of an ahead post (owner's card, 2026-12-30: "AI picks, you
see them first"): ``pick_pictures`` takes stored, active pictures of the brand that fit the
format and are licensed on the post's day, the ones that match the post's words first, and
never one with an unclear licence. People see them on the post before they approve it.
"""

import re
from dataclasses import replace
from datetime import date
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.creative import formats, licences, media, qa
from mos.creative.models import (
    OPEN_PRODUCTION,
    AdaptationProduction,
    AssetVersion,
    AutoPost,
    ChannelAdaptation,
    ContentBrief,
    CreativeAsset,
    MasterContent,
)
from mos.planning.models import CalendarEntry

# How many of the brand's newest pictures are weighed for one post.
MAX_CANDIDATES: Final = 200
_WORD: Final = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
# Licence states a picture may go out with (never "missing", "expired" or "not_started").
_LICENSED: Final = frozenset({"valid", "expiring"})


async def is_ahead(session: AsyncSession, calendar_entry_id: UUID) -> bool:
    """Whether the AI team writes this entry's post ahead."""
    found = await session.scalar(
        select(AutoPost.ahead).where(AutoPost.calendar_entry_id == calendar_entry_id)
    )
    return bool(found)


async def brief_written_from(session: AsyncSession, brief: ContentBrief) -> bool:
    """Whether the main version may be written from ``brief``: it is approved, or it waits
    for its yes, could be approved now (every check passed), and its post is written
    ahead."""
    if brief.status == "approved":
        return True
    return (
        brief.status == "in_review"
        and await is_ahead(session, brief.calendar_entry_id)
        and await qa.approvable(session, "content_brief", brief.id)
    )


async def master_written_from(session: AsyncSession, master: MasterContent) -> bool:
    """Whether the channel post may be written from ``master``: it is approved, or it waits
    for its yes with every check passed, its brief may be written from, and its post is
    written ahead."""
    if master.status == "approved":
        return True
    if master.status != "in_qa" or not await is_ahead(session, master.calendar_entry_id):
        return False
    if not await qa.approvable(session, "master_content", master.id):
        return False
    brief = await session.get(ContentBrief, master.brief_id)
    return brief is not None and await brief_written_from(session, brief)


def _words(*texts: str | None) -> set[str]:
    return {w.lower() for t in texts if t for w in _WORD.findall(t)}


async def pick_pictures(
    session: AsyncSession, entry: CalendarEntry, about: str | None, on: date
) -> tuple[UUID, ...]:
    """The pictures for ``entry``'s post, as many as its format needs at least (none when
    the format shows none, or when the library has too few that fit: a person picks then).
    Each is the newest stored version of an active picture or video of the brand, in the
    entry's realm, that fits the format on its own and is licensed on ``on``. Pictures that
    share words with the post (its topic, ``about``) come first, then ones no post shows
    yet (nor is being written with), then the newest."""
    limits = formats.limits(entry.channel, entry.format)
    if limits is None or limits.min_media <= 0:
        return ()
    kinds = [k for k, v in (("image", limits.images), ("video", limits.videos)) if v is not None]
    if not kinds:
        return ()
    rows = (
        await session.execute(
            select(AssetVersion, CreativeAsset)
            .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
            .where(
                CreativeAsset.brand_id == entry.brand_id,
                CreativeAsset.status == "active",
                CreativeAsset.kind.in_(kinds),
                CreativeAsset.data_realm == entry.data_realm,
                AssetVersion.status == "stored",
            )
            .order_by(AssetVersion.created_at.desc(), AssetVersion.id.desc())
            .limit(MAX_CANDIDATES)
        )
    ).all()
    newest: dict[UUID, tuple[AssetVersion, CreativeAsset]] = {}
    for version, asset in rows:
        newest.setdefault(asset.id, (version, asset))
    if not newest:
        return ()
    ids = [v.id for v, _ in newest.values()]
    # Pictures another post already shows or is being written with (a draft, or a request
    # still open), so a month of posts picked together does not show one picture each time.
    shown_ids: set[UUID] = set()
    for row in await session.scalars(
        select(ChannelAdaptation.asset_version_ids).where(
            ChannelAdaptation.brand_id == entry.brand_id,
            ChannelAdaptation.status.in_(("draft", "in_qa", "approved")),
        )
    ):
        shown_ids.update(row or ())
    for targets in await session.scalars(
        select(AdaptationProduction.targets).where(
            AdaptationProduction.brand_id == entry.brand_id,
            AdaptationProduction.status.in_(OPEN_PRODUCTION),
        )
    ):
        for target in targets or ():
            shown_ids.update(UUID(str(i)) for i in target.get("asset_version_ids") or ())
    states = {
        ids[s.position]: s.state for s in await licences.shown(session, entry.brand_id, ids, on)
    }
    wanted = _words(entry.topic, entry.brief, about)
    order = sorted(
        newest.values(),
        key=lambda pair: (
            -len(wanted & _words(pair[1].title, *pair[1].tags)),
            pair[0].id in shown_ids,
        ),
    )
    # Each picture on its own, against the format's limits for one picture.
    one = replace(limits, min_media=1, max_media=1)
    chosen: list[AssetVersion] = []
    for version, _asset in order:
        if states.get(version.id) not in _LICENSED:
            continue
        if formats.breaches(one, {}, [media.media_of(version)]):
            continue
        chosen.append(version)
        if len(chosen) == limits.min_media:
            together = [media.media_of(v) for v in chosen]
            return () if formats.breaches(limits, {}, together) else tuple(v.id for v in chosen)
    return ()
