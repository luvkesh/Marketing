"""Fan Photos: reuse a customer's own post about the brand only with the owner's yes.

The steps, each kept in the record (``fan_photo_event``, insert-only):

1. **Added.** A person pastes the post's link and who posted it (Instagram photo tags and
   caption mentions are read by the Instagram reader in part 2; Facebook's tagged posts do
   not name the poster through the API, so they are always added by a person).
2. **Asked.** The ask is drafted here, in code, from a fixed template: it thanks the owner,
   says what the brand would like to do with the post (its own pages, or its pages and its
   ads), promises credit, says they can change their mind at any time, and asks them to
   reply with the brand's yes words (``#YesAeroSaver``). A person edits it, sends it
   themselves (a comment, a message, an email) and says where. Nothing is sent from here.
3. **Agreed** or **declined.** A person records the owner's answer with the owner's own
   words and where they said it. An answer in a comment must hold the yes words, so the
   record shows the owner answered the ask. A yes is only possible after an ask, so the
   record always holds what was agreed to.
4. **Photo kept.** After a yes, a person puts the photo in Files and picks it here. The
   file gets a ``licensed`` licence naming the owner, the ask and their words, the scope
   and the post's link (reference ``fan-photo:<id>``) and the tag ``fan-photo``. Before the
   yes there is no such licence, so QA (``licences_valid``) and the publishing engine refuse
   any post that shows the file.
5. **Withdrawn.** When the owner changes their mind, a person records it. The licence is
   replaced by one that ended yesterday, and the file is archived: QA and the publishing
   engine then stop every draft and scheduled post that shows it. Posts already published
   are listed (``uses``) for a person to take down.

Recording an answer is a person's job: the system and agents cannot (``person_required``).
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.fan_photo_models import (
    MAX_CAPTION,
    MAX_HANDLE,
    MAX_REQUEST,
    MAX_TAG,
    MAX_URL,
    MAX_WORDS,
    SCOPES,
    STATUSES,
    VIA,
    FanPhoto,
    FanPhotoEvent,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import assets, licences
from mos.creative.models import AssetVersion, ChannelAdaptation, CreativeAsset
from mos.publishing.models import LIVE, Publication
from mos.tenancy.models import Brand

TAG: Final = "fan-photo"
REFERENCE: Final = "fan-photo:"
KEEPABLE_KINDS: Final = ("image", "video")
HOSTS: Final = {
    "instagram.com": "instagram",
    "facebook.com": "facebook",
    "fb.com": "facebook",
    "fb.watch": "facebook",
    "tiktok.com": "tiktok",
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "x.com": "x",
    "twitter.com": "x",
    "threads.net": "threads",
    "threads.com": "threads",
}
PLATFORM_NAMES: Final = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "x": "X",
    "threads": "Threads",
    "other": "the web",
}
VIA_NAMES: Final = {
    "comment": "in a comment",
    "message": "in a message",
    "email": "by email",
    "in_person": "in person",
    "other": "elsewhere",
}
HANDLE: Final = re.compile(rf"^[\w.\-]{{1,{MAX_HANDLE}}}$")


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def platform_of(url: str) -> str:
    """The platform a post's link is on, from its host (``www.`` and ``m.`` aside)."""
    host = _host(url)
    for known, platform in HOSTS.items():
        if host == known or host.endswith("." + known):
            return platform
    return "other"


def clean_url(url: str) -> str:
    out = url.strip()
    parts = urlsplit(out)
    if parts.scheme != "https" or not parts.hostname or len(out) > MAX_URL:
        raise ProblemError(422, "validation_failed", "give the post's https:// link")
    return out


def clean_handle(handle: str) -> str:
    out = handle.strip().removeprefix("@").strip()
    if not HANDLE.match(out):
        raise ProblemError(
            422,
            "validation_failed",
            "give who posted it as their handle, for example @goa_trips",
        )
    return out


def agree_tag(brand_name: str) -> str:
    """The words that say yes: ``#Yes`` and the brand's name in one word."""
    words = re.findall(r"\w+", brand_name)
    joined = "".join(w[:1].upper() + w[1:] for w in words) or "Please"
    return f"#Yes{joined}"[:MAX_TAG]


def has_tag(words: str, tag: str) -> bool:
    return tag.casefold() in words.casefold()


def draft_ask(brand_name: str, handle: str, tag: str, scope: str) -> str:
    """The ask, in code: what the brand would do with the post, credit, the way to say yes,
    and that they can change their mind."""
    where = (
        "on our own social pages and in our ads"
        if scope == "posts_and_ads"
        else ("on our own social pages")
    )
    text = (
        f"Hi @{handle}, we love this post, thank you for sharing it!\n\n"
        f"May {brand_name} share it {where}, with credit to you (@{handle})? "
        f"If yes, please reply {tag}.\n\n"
        "You can change your mind at any time: just tell us and we will stop using it."
    )
    return text[:MAX_REQUEST]


@dataclass(frozen=True)
class Use:
    """A post that shows the fan photo."""

    publication_id: UUID
    adaptation_id: UUID
    channel: str
    status: str
    url: str | None
    scheduled_at: datetime


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person records a fan photo's steps")
    return ctx.user_id


def _text(value: str | None, limit: int, what: str) -> str | None:
    if value is None:
        return None
    out = value.strip()
    if len(out) > limit:
        raise ProblemError(422, "validation_failed", f"{what} is at most {limit} characters")
    return out or None


def _proof(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return clean_url(value)


async def _brand(session: AsyncSession, brand_id: UUID) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


async def _event(
    session: AsyncSession,
    ctx: OrgContext,
    row: FanPhoto,
    kind: str,
    *,
    words: str | None = None,
    via: str | None = None,
    proof_url: str | None = None,
    asset_id: UUID | None = None,
) -> None:
    session.add(
        FanPhotoEvent(
            id=uuid7(),
            organization_id=row.organization_id,
            brand_id=row.brand_id,
            fan_photo_id=row.id,
            kind=kind,
            words=words,
            via=via,
            proof_url=proof_url,
            asset_id=asset_id,
            by_user=ctx.user_id,
            at=datetime.now(UTC),
        )
    )
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"fan_photo.{kind}",
        "fan_photo",
        row.id,
        {"brand_id": str(row.brand_id), "status": row.status, "via": via},
    )


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    post_url: str,
    author_handle: str,
    caption: str | None = None,
    scope: str = "posts",
    realm: str = "live",
) -> FanPhoto:
    """A person adds a customer's post by its link."""
    _person(ctx)
    url = clean_url(post_url)
    if scope not in SCOPES:
        raise ProblemError(422, "validation_failed", f"unknown scope {scope!r}")
    brand = await _brand(session, brand_id)
    existing = await session.scalar(
        select(FanPhoto).where(FanPhoto.brand_id == brand_id, FanPhoto.post_url == url)
    )
    if existing is not None:
        raise ProblemError(
            409,
            "already_added",
            "This post is already on your fan photos.",
            {"id": str(existing.id)},
        )
    row = FanPhoto(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        platform=platform_of(url),
        post_url=url,
        author_handle=clean_handle(author_handle),
        caption=_text(caption, MAX_CAPTION, "the caption"),
        found_by="person",
        status="found",
        agree_tag=agree_tag(brand.name),
        scope=scope,
        data_realm=realm,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await _event(session, ctx, row, "added")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[FanPhoto]:
    """Newest first."""
    query = select(FanPhoto).where(FanPhoto.brand_id == brand_id)
    if status is not None:
        if status not in STATUSES:
            raise ProblemError(422, "validation_failed", f"unknown status {status!r}")
        query = query.where(FanPhoto.status == status)
    query = query.order_by(FanPhoto.created_at.desc(), FanPhoto.id.desc())
    return list(await session.scalars(query.limit(limit).offset(offset)))


async def counted(session: AsyncSession, brand_id: UUID) -> dict[str, int]:
    """How many fan photos are in each state (every state named, zero included)."""
    rows = await session.execute(
        select(FanPhoto.status, func.count())
        .where(FanPhoto.brand_id == brand_id)
        .group_by(FanPhoto.status)
    )
    out = dict.fromkeys(STATUSES, 0)
    for status, n in rows:
        out[status] = n
    return out


async def get(session: AsyncSession, brand_id: UUID, fan_photo_id: UUID) -> FanPhoto:
    row = await session.get(FanPhoto, fan_photo_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("fan photo")
    return row


async def history(session: AsyncSession, fan_photo_id: UUID) -> list[FanPhotoEvent]:
    """Oldest first: the record as it happened."""
    rows = await session.scalars(
        select(FanPhotoEvent)
        .where(FanPhotoEvent.fan_photo_id == fan_photo_id)
        .order_by(FanPhotoEvent.at, FanPhotoEvent.id)
    )
    return list(rows)


async def histories(
    session: AsyncSession, fan_photo_ids: list[UUID]
) -> dict[UUID, list[FanPhotoEvent]]:
    """Each fan photo's record, oldest first, in one read."""
    out: dict[UUID, list[FanPhotoEvent]] = {i: [] for i in fan_photo_ids}
    if not fan_photo_ids:
        return out
    rows = await session.scalars(
        select(FanPhotoEvent)
        .where(FanPhotoEvent.fan_photo_id.in_(fan_photo_ids))
        .order_by(FanPhotoEvent.at, FanPhotoEvent.id)
    )
    for e in rows:
        out[e.fan_photo_id].append(e)
    return out


async def _locked(session: AsyncSession, brand_id: UUID, fan_photo_id: UUID) -> FanPhoto:
    row = await session.get(FanPhoto, fan_photo_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("fan photo")
    return row


def _expect(row: FanPhoto, *allowed: str) -> None:
    if row.status not in allowed:
        raise ProblemError(
            409, "fan_photo_state", f"This fan photo is {row.status}, so that step is not open."
        )


async def suggested_ask(
    session: AsyncSession, brand_id: UUID, fan_photo_id: UUID, scope: str | None = None
) -> str:
    """The ask as drafted for this post (for a person to edit and send)."""
    row = await get(session, brand_id, fan_photo_id)
    scope = scope or row.scope
    if scope not in SCOPES:
        raise ProblemError(422, "validation_failed", f"unknown scope {scope!r}")
    brand = await _brand(session, brand_id)
    return draft_ask(brand.name, row.author_handle, row.agree_tag, scope)


async def asked(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fan_photo_id: UUID,
    *,
    request: str,
    via: str,
    scope: str,
) -> FanPhoto:
    """A person sent the ask themselves. The words sent are kept: the owner's yes is a yes
    to them. Asking again (a second message) keeps both."""
    _person(ctx)
    words = _text(request, MAX_REQUEST, "the message")
    if via not in VIA:
        raise ProblemError(422, "validation_failed", f"unknown place {via!r}")
    if scope not in SCOPES:
        raise ProblemError(422, "validation_failed", f"unknown scope {scope!r}")
    row = await _locked(session, brand_id, fan_photo_id)
    _expect(row, "found", "asked")
    if words is None or not has_tag(words, row.agree_tag):
        raise ProblemError(
            422,
            "tag_missing",
            f"Keep {row.agree_tag} in the message: it is how they say yes.",
        )
    row.request, row.scope, row.status = words, scope, "asked"
    await session.flush()
    await _event(session, ctx, row, "asked", words=words, via=via)
    return row


async def answered(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fan_photo_id: UUID,
    *,
    yes: bool,
    words: str | None,
    via: str,
    proof_url: str | None = None,
    from_owner: bool = False,
) -> FanPhoto:
    """A person records the owner's answer to the ask, in the owner's own words."""
    _person(ctx)
    said = _text(words, MAX_WORDS, "their words")
    if via not in VIA:
        raise ProblemError(422, "validation_failed", f"unknown place {via!r}")
    proof = _proof(proof_url)
    row = await _locked(session, brand_id, fan_photo_id)
    _expect(row, "asked")
    if yes:
        if not from_owner:
            raise ProblemError(
                422,
                "owner_required",
                f"Only @{row.author_handle}, who posted it, can say yes.",
            )
        if said is None:
            raise ProblemError(422, "words_required", "Copy in what they said.")
        if via == "comment" and not has_tag(said, row.agree_tag):
            raise ProblemError(
                422,
                "tag_missing",
                f"A yes in a comment has {row.agree_tag} in it, as the ask said.",
            )
    row.status = "agreed" if yes else "declined"
    await session.flush()
    await _event(session, ctx, row, row.status, words=said, via=via, proof_url=proof)
    return row


async def _yes(session: AsyncSession, row: FanPhoto) -> FanPhotoEvent:
    found = await session.scalar(
        select(FanPhotoEvent)
        .where(FanPhotoEvent.fan_photo_id == row.id, FanPhotoEvent.kind == "agreed")
        .order_by(FanPhotoEvent.at.desc(), FanPhotoEvent.id.desc())
        .limit(1)
    )
    if found is None:  # a database check makes this impossible for an agreed row
        raise ProblemError(409, "fan_photo_state", "There is no yes on record.")
    return found


def _licensor(row: FanPhoto) -> str:
    return f"@{row.author_handle} on {PLATFORM_NAMES[row.platform]}"[:200]


def scope_text(row: FanPhoto) -> str:
    where = (
        "Our own social pages and our ads"
        if row.scope == "posts_and_ads"
        else "Our own social pages (not ads)"
    )
    return f"{where}, with credit to @{row.author_handle}."


async def keep_photo(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fan_photo_id: UUID, asset_id: UUID
) -> FanPhoto:
    """After a yes, the photo a person put in Files becomes usable: its licence names the
    owner, what they agreed to and their words."""
    _person(ctx)
    row = await _locked(session, brand_id, fan_photo_id)
    _expect(row, "agreed")
    if row.asset_id is not None:
        raise ProblemError(409, "photo_kept", "This fan photo already has its file.")
    asset = await assets.get_asset(session, brand_id, asset_id)
    if asset.kind not in KEEPABLE_KINDS or asset.status != "active":
        raise ProblemError(422, "validation_failed", "pick a picture or video in Files")
    if not await assets.has_content(session, asset.id):
        raise ProblemError(409, "asset_empty", "This file has no picture or video in it yet.")
    taken = await session.scalar(select(FanPhoto.id).where(FanPhoto.asset_id == asset.id))
    if taken is not None:
        raise ProblemError(409, "asset_taken", "This file is another fan photo already.")
    yes = await _yes(session, row)
    day = await licences.today(session, brand_id)
    said = (
        f"@{row.author_handle} said yes {VIA_NAMES.get(yes.via or '', '')} on"
        f" {yes.at.date().isoformat()}: \u201c{yes.words}\u201d"
    )
    terms = f"{said}\nWhat they were asked: {row.request}"[:4000]
    await licences.record(
        session,
        ctx,
        brand_id,
        asset.id,
        licences.Terms(
            basis="licensed",
            licensor=_licensor(row),
            terms=terms,
            scope=scope_text(row),
            source_url=row.post_url,
            reference=f"{REFERENCE}{row.id}",
            starts_on=day,
        ),
    )
    tags = assets.clean_tags([*asset.tags, TAG])
    if len(tags) <= 20:
        asset.tags = tags
    row.asset_id = asset.id
    await session.flush()
    await _event(session, ctx, row, "photo_kept", asset_id=asset.id)
    return row


async def uses(session: AsyncSession, brand_id: UUID, asset_id: UUID | None) -> list[Use]:
    """The posts that show the file: scheduled, waiting or live (newest first)."""
    if asset_id is None:
        return []
    versions = list(
        await session.scalars(
            select(AssetVersion.id).where(
                AssetVersion.asset_id == asset_id, AssetVersion.brand_id == brand_id
            )
        )
    )
    if not versions:
        return []
    rows = await session.execute(
        select(
            Publication.id,
            Publication.adaptation_id,
            Publication.channel,
            Publication.status,
            Publication.url,
            Publication.scheduled_at,
        )
        .join(ChannelAdaptation, ChannelAdaptation.id == Publication.adaptation_id)
        .where(
            Publication.brand_id == brand_id,
            Publication.status.in_(LIVE),
            ChannelAdaptation.asset_version_ids.overlap(versions),
        )
        .order_by(Publication.scheduled_at.desc(), Publication.id)
    )
    return [Use(*r) for r in rows]


async def withdrawn(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fan_photo_id: UUID,
    *,
    words: str | None,
    via: str,
    proof_url: str | None = None,
) -> FanPhoto:
    """The owner changed their mind: the photo's licence ends (yesterday, so it is expired
    today in the brand's time zone) and the file is archived. QA and the publishing engine
    then stop every post that shows it; published ones are listed by ``uses``."""
    _person(ctx)
    said = _text(words, MAX_WORDS, "their words")
    if via not in VIA:
        raise ProblemError(422, "validation_failed", f"unknown place {via!r}")
    proof = _proof(proof_url)
    row = await _locked(session, brand_id, fan_photo_id)
    _expect(row, "agreed")
    row.status = "withdrawn"
    await session.flush()
    if row.asset_id is not None:
        day: date = await licences.today(session, brand_id)
        quote = f": \u201c{said}\u201d" if said else ""
        await licences.record(
            session,
            ctx,
            brand_id,
            row.asset_id,
            licences.Terms(
                basis="licensed",
                licensor=_licensor(row),
                terms=(
                    f"@{row.author_handle} changed their mind {VIA_NAMES[via]} on"
                    f" {day.isoformat()}{quote}. Do not use this photo."
                )[:4000],
                scope="None: permission withdrawn.",
                source_url=row.post_url,
                reference=f"{REFERENCE}{row.id}",
                expires_on=day - timedelta(days=1),
            ),
        )
        asset = await session.get(CreativeAsset, row.asset_id)
        if asset is not None and asset.status == "active":
            await assets.set_status(session, ctx, brand_id, asset.id, "archived")
    await _event(
        session, ctx, row, "withdrawn", words=said, via=via, proof_url=proof, asset_id=row.asset_id
    )
    return row


async def dismissed(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fan_photo_id: UUID, *, back: bool
) -> FanPhoto:
    """Not worth asking (from found), or back to found."""
    _person(ctx)
    row = await _locked(session, brand_id, fan_photo_id)
    if back:
        _expect(row, "dismissed")
        row.status = "found"
    else:
        _expect(row, "found")
        row.status = "dismissed"
    await session.flush()
    await _event(session, ctx, row, "reopened" if back else "dismissed")
    return row
