"""The video maker (backlog 4.2.7): people in videos, planned videos, and making them.

People (``presenter``): the brand's own model, from one to five photos and a consent that
a person ticks (who, when and the words they agreed to are kept), or a person the AI makes
from a description (a generated portrait). A shot that shows the person starts from a
picture of them in the shot's scene, made with their photos as references, so their face
stays the same across shots; without a picture model that takes references, the shot
starts from their first photo.

A project is a plan (``mos.creative.video_plan.Storyboard``), its length and sizes, and
optionally a person, a product picture and licensed music from the media library. Making
it (``make``) needs a plan with no blocking finding. The ``VideoMaker`` workflow then:

1. ``stills``: makes each shot's start picture when it shows the person, starts from the
   product picture or puts the logo in the scene (the picture model draws the product or
   the logo into the scene as a real part of it, never pasted on);
2. ``voice_overs``: reads each shot's voice line aloud in the plan's language, in a voice
   the brand has not used lately unless the plan names one (``mos.creative.voices``), at
   the pace's speaking rate (ADR-037);
3. ``clips``: asks for each shot's clip, tall (9:16), through the video jobs of
   ``mos.creative.videos`` (the same request returns the clip already made, at no cost);
4. waits until every clip is made, then ``cut`` makes each size from the same clips, with
   the words laid out for that size, the logo revealed in the ending, the voice-over, and
   the music lowered under the voice.

Adding a size later cuts it from the clips already made. Nothing here publishes: a cut is
a video in the media library, and posting it goes through approvals and the publishing
engine like any other.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, generations, licences, video_cut, video_plan, videos, voices
from mos.creative.models import AssetVersion, CreativeAsset
from mos.creative.video_maker_models import (
    FORMAT_IDS,
    MAX_PHOTOS,
    OPEN_PROJECT,
    Presenter,
    VideoCut,
    VideoProject,
)
from mos.creative.video_models import OPEN_STATUSES, VideoJob
from mos.model_gateway.media import (
    KEYFRAME_MAX_SIDE,
    KEYFRAME_MIN_SIDE,
    KEYFRAME_TYPES,
    ImageRequest,
    MediaGateway,
    Reference,
    SpeechRequest,
    VideoRequest,
)
from mos.outbox import service as outbox

MAKE_REQUESTED: Final = "creative.video_project_make_requested"
CONSENT_TEXT: Final = (
    "This person agreed, in writing, to appear in AI-made videos and pictures for this brand, "
    "and I may use these photos of them."
)
PORTRAIT: Final = (
    "A photorealistic portrait of {who}. Head and shoulders, looking at the camera, natural "
    "soft light, plain light background, sharp focus, no text."
)
STILL_SIZE: Final = "9:16"
CLIP_RESOLUTION: Final = "720p"
MAX_LIST: Final = 100
MAX_CLIP_BYTES: Final = videos.MAX_VIDEO_BYTES
MAX_MUSIC_BYTES: Final = 50 * 1024 * 1024
MAX_PICTURE_BYTES: Final = 7 * 1024 * 1024
MAX_VOICE_BYTES: Final = 20 * 1024 * 1024
# How many of the brand's latest voiced videos a new video's voice is chosen against.
RECENT_VOICES: Final = 12


# --- people ---------------------------------------------------------------------------------


async def _photo(session: AsyncSession, brand_id: UUID, version_id: UUID) -> AssetVersion:
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    asset = await session.get(CreativeAsset, version.asset_id)
    usable = (
        version.status == "stored"
        and asset is not None
        and asset.status == "active"
        and version.detected_type in KEYFRAME_TYPES
        and version.width is not None
        and version.height is not None
        and min(version.width, version.height) >= KEYFRAME_MIN_SIDE
        and max(version.width, version.height) <= KEYFRAME_MAX_SIDE
        and version.size_bytes <= MAX_PICTURE_BYTES
    )
    if not usable:
        raise ProblemError(
            422,
            "photo_unusable",
            f"a photo is a stored JPEG or PNG of {KEYFRAME_MIN_SIDE} to {KEYFRAME_MAX_SIDE} "
            "pixels a side, at most 7 MB",
            {"version_id": str(version_id)},
        )
    return version


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person adds people to the brand's videos")
    return ctx.actor_id


async def add_own_presenter(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    name: str,
    photo_version_ids: list[UUID],
    consent: bool,
    description: str | None = None,
) -> Presenter:
    """The brand's own model, from their photos, once a person confirms their consent."""
    user = _person(ctx)
    if not consent:
        raise ProblemError(
            422, "consent_required", "confirm that the person agreed to appear in AI-made videos"
        )
    ids = list(dict.fromkeys(photo_version_ids))
    if not 1 <= len(ids) <= MAX_PHOTOS:
        raise ProblemError(422, "validation_failed", f"give 1 to {MAX_PHOTOS} photos")
    for version_id in ids:
        await _photo(session, brand_id, version_id)
    row = Presenter(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=" ".join(name.split())[:80],
        kind="own_photos",
        status="active",
        description=(description or "").strip()[:600] or None,
        photo_version_ids=[str(v) for v in ids],
        consent_by=user,
        consent_at=datetime.now(UTC),
        consent_text=CONSENT_TEXT,
        created_by_type="user",
        created_by_id=user,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "presenter.added",
        "presenter",
        row.id,
        {
            "brand_id": str(brand_id),
            "kind": row.kind,
            "photos": row.photo_version_ids,
            "consent_by": str(user),
            "consent_text": CONSENT_TEXT,
        },
    )
    return row


@dataclass(frozen=True)
class MadePresenter:
    presenter: Presenter
    # The portrait to verify once the transaction commits (``assets.verify``).
    portrait: AssetVersion
    cost_nanos: int


async def add_ai_presenter(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    store: ObjectStore,
    brand_id: UUID,
    *,
    name: str,
    description: str,
    seed: int = 0,
    max_cost_nanos: int | None = None,
) -> MadePresenter:
    """A new person the AI makes from a description: a generated portrait becomes their
    photo. They are not a real person, and every video with them is AI-made."""
    user = _person(ctx)
    who = " ".join(description.split())[:600]
    if len(who) < 10:
        raise ProblemError(422, "validation_failed", "describe the person in a few words")
    made = await generations.generate_image(
        session,
        ctx,
        media,
        store,
        brand_id,
        ImageRequest(PORTRAIT.format(who=who), aspect_ratio="4:5", seed=seed),
        title=f"Person: {' '.join(name.split())[:60]}",
        tags=["presenter"],
        max_cost_nanos=max_cost_nanos,
    )
    row = Presenter(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=" ".join(name.split())[:80],
        kind="ai_made",
        status="active",
        description=who,
        photo_version_ids=[str(made.version.id)],
        created_by_type="user",
        created_by_id=user,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "presenter.added",
        "presenter",
        row.id,
        {"brand_id": str(brand_id), "kind": row.kind, "photos": row.photo_version_ids},
    )
    return MadePresenter(row, made.version, made.cost_nanos)


async def get_presenter(session: AsyncSession, brand_id: UUID, presenter_id: UUID) -> Presenter:
    row = await session.get(Presenter, presenter_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("presenter")
    return row


async def list_presenters(
    session: AsyncSession, brand_id: UUID, *, archived: bool = False
) -> list[Presenter]:
    query = select(Presenter).where(Presenter.brand_id == brand_id)
    if not archived:
        query = query.where(Presenter.status == "active")
    rows = await session.scalars(query.order_by(Presenter.created_at.desc(), Presenter.id.desc()))
    return list(rows)


async def archive_presenter(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, presenter_id: UUID
) -> Presenter:
    """The person is no longer used in new videos (videos already made keep them)."""
    row = await get_presenter(session, brand_id, presenter_id)
    if row.status != "archived":
        row.status = "archived"
        await session.flush()
        await audit.record(
            session, ctx, "presenter.archived", "presenter", row.id, {"brand_id": str(brand_id)}
        )
    return row


# --- projects -------------------------------------------------------------------------------


def _formats(formats: list[str]) -> list[str]:
    wanted = list(dict.fromkeys(formats))
    if not wanted or any(f not in FORMAT_IDS for f in wanted):
        raise ProblemError(422, "validation_failed", f"sizes are some of {', '.join(FORMAT_IDS)}")
    return wanted


async def _music(session: AsyncSession, brand_id: UUID, version_id: UUID) -> AssetVersion:
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    asset = await session.get(CreativeAsset, version.asset_id)
    if (
        version.status != "stored"
        or asset is None
        or asset.kind != "audio"
        or asset.status != "active"
        or version.size_bytes > MAX_MUSIC_BYTES
    ):
        raise ProblemError(422, "music_unusable", "the music is a stored sound of the brand")
    licence = (await licences.current(session, [asset.id])).get(asset.id)
    if licences.state(licence, await licences.today(session, brand_id)) not in {
        "valid",
        "expiring",
    }:
        raise ProblemError(
            422, "music_unlicensed", "the music needs a current licence (stock sounds have one)"
        )
    return version


async def _check_links(
    session: AsyncSession,
    brand_id: UUID,
    presenter_id: UUID | None,
    product_version_id: UUID | None,
    music_version_id: UUID | None,
) -> None:
    if presenter_id is not None:
        person = await get_presenter(session, brand_id, presenter_id)
        if person.status != "active":
            raise ProblemError(409, "presenter_archived", "this person is no longer used")
    if product_version_id is not None:
        await _photo(session, brand_id, product_version_id)
    if music_version_id is not None:
        await _music(session, brand_id, music_version_id)


async def create_project(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    title: str,
    target_seconds: int,
    formats: list[str],
    storyboard: video_plan.Storyboard,
    presenter_id: UUID | None = None,
    product_version_id: UUID | None = None,
    music_version_id: UUID | None = None,
) -> VideoProject:
    if not video_plan.MIN_SECONDS <= target_seconds <= video_plan.MAX_SECONDS:
        raise ProblemError(422, "validation_failed", "a video is 6 to 60 seconds")
    await _check_links(session, brand_id, presenter_id, product_version_id, music_version_id)
    actor_type, actor_id = assets.actor(ctx)
    row = VideoProject(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        title=" ".join(title.split())[:200],
        status="draft",
        target_seconds=target_seconds,
        formats=_formats(formats),
        storyboard=storyboard.model_dump(mode="json"),
        presenter_id=presenter_id,
        product_version_id=product_version_id,
        music_version_id=music_version_id,
        shots={},
        make_count=0,
        cost_nanos=0,
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.created",
        "video_project",
        row.id,
        {"brand_id": str(brand_id), "formats": row.formats, "seconds": target_seconds},
    )
    return row


async def get_project(session: AsyncSession, brand_id: UUID, project_id: UUID) -> VideoProject:
    row = await session.get(VideoProject, project_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("video project")
    return row


async def list_projects(
    session: AsyncSession, brand_id: UUID, *, limit: int = 50
) -> list[VideoProject]:
    rows = await session.scalars(
        select(VideoProject)
        .where(VideoProject.brand_id == brand_id)
        .order_by(VideoProject.created_at.desc(), VideoProject.id.desc())
        .limit(min(limit, MAX_LIST))
    )
    return list(rows)


async def cuts(session: AsyncSession, project_id: UUID) -> list[VideoCut]:
    rows = await session.scalars(
        select(VideoCut).where(VideoCut.project_id == project_id).order_by(VideoCut.format)
    )
    return list(rows)


_UNSET: Final = object()


async def update_project(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    project_id: UUID,
    changes: dict[str, Any],
) -> VideoProject:
    """Changes the plan, title, length, sizes, person, product picture or music while the
    video is not being made."""
    row = await get_project(session, brand_id, project_id)
    if row.status == "drafting":
        raise ProblemError(409, "being_planned", "wait until the AI has planned the video")
    if row.status in OPEN_PROJECT:
        raise ProblemError(409, "being_made", "wait until the video is made to change it")
    links = {
        k: changes.get(k, getattr(row, k))
        for k in ("presenter_id", "product_version_id", "music_version_id")
    }
    await _check_links(session, brand_id, **links)
    if "title" in changes:
        row.title = " ".join(str(changes["title"]).split())[:200]
    if "target_seconds" in changes:
        seconds = int(changes["target_seconds"])
        if not video_plan.MIN_SECONDS <= seconds <= video_plan.MAX_SECONDS:
            raise ProblemError(422, "validation_failed", "a video is 6 to 60 seconds")
        row.target_seconds = seconds
    if "formats" in changes:
        row.formats = _formats(list(changes["formats"]))
    if "storyboard" in changes:
        board = changes["storyboard"]
        row.storyboard = board.model_dump(mode="json")
    for key, value in links.items():
        setattr(row, key, value)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.changed",
        "video_project",
        row.id,
        {"brand_id": str(brand_id), "fields": sorted(changes)},
    )
    return row


def board_of(row: VideoProject) -> video_plan.Storyboard:
    return video_plan.Storyboard.model_validate(row.storyboard)


async def brand_tier(session: AsyncSession, brand_id: UUID) -> str | None:
    """The brand's tier (ultra luxury ... budget) from its brand card, when it has one."""
    try:
        from mos.creative import brand_card  # type: ignore[attr-defined, unused-ignore]
    except ImportError:  # the brand card arrives with its own change
        return None
    card = await brand_card.load(session, brand_id)
    tier = getattr(card, "tier", None)
    return tier if isinstance(tier, str) else None


async def has_logo(session: AsyncSession, brand_id: UUID) -> bool:
    return await _logo_version(session, brand_id) is not None


async def _logo_version(session: AsyncSession, brand_id: UUID) -> AssetVersion | None:
    """The brand's newest stored logo picture (PNG or JPEG) from the media library."""
    return await session.scalar(
        select(AssetVersion)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(
            CreativeAsset.brand_id == brand_id,
            CreativeAsset.kind == "logo",
            CreativeAsset.status == "active",
            AssetVersion.status == "stored",
            AssetVersion.detected_type.in_(("image/png", "image/jpeg")),
            AssetVersion.size_bytes <= MAX_PICTURE_BYTES,
        )
        .order_by(CreativeAsset.created_at.desc(), AssetVersion.version.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class Review:
    findings: list[video_plan.Finding]
    seconds: float
    shots: int
    # What the clips and start pictures are expected to cost (a clip already made costs
    # nothing again); None when no video provider is on.
    estimate_nanos: int | None
    currency: str | None
    # Who reads the voice lines (None when no shot has one).
    voice: str | None = None


async def recent_voices(
    session: AsyncSession, brand_id: UUID, language: str, but: UUID | None = None
) -> list[str]:
    """The voices of the brand's latest voiced videos in ``language``, newest first."""
    query = (
        select(VideoProject.shots["_voice"].astext)
        .where(
            VideoProject.brand_id == brand_id,
            VideoProject.shots["_voice"].astext.is_not(None),
            VideoProject.shots["_language"].astext == language,
        )
        .order_by(VideoProject.created_at.desc())
        .limit(RECENT_VOICES)
    )
    if but is not None:
        query = query.where(VideoProject.id != but)
    return [v for v in (await session.scalars(query)).all() if v]


async def voice_for(session: AsyncSession, row: VideoProject) -> str:
    """The plan's voice; else the one this video already speaks in; else a voice the brand
    has not used lately in the plan's language."""
    narration = board_of(row).narration
    if narration.voice and voices.offered(narration.voice, narration.language):
        return narration.voice
    plan = row.shots or {}
    kept = plan.get("_voice")
    if (
        isinstance(kept, str)
        and plan.get("_language") == narration.language
        and voices.offered(kept, narration.language)
        and (narration.gender is None or voices.BY_ID[kept].gender == narration.gender)
    ):
        return kept
    recent = await recent_voices(session, row.brand_id, narration.language, row.id)
    return voices.pick(narration.language, recent, narration.gender).id


def speech_request(board: video_plan.Storyboard, voice: str, line: str) -> SpeechRequest:
    return SpeechRequest(
        voices.sentences(line),
        voice,
        board.narration.language,
        rate_percent=voices.RATE[board.pace],
        pause_ms=voices.PAUSE_MS[board.pace],
    )


async def review(session: AsyncSession, media: MediaGateway | None, row: VideoProject) -> Review:
    board = board_of(row)
    found = video_plan.check(
        board,
        target_seconds=row.target_seconds,
        tier=await brand_tier(session, row.brand_id),
        has_presenter=row.presenter_id is not None,
        has_product_picture=row.product_version_id is not None,
        has_logo=await has_logo(session, row.brand_id),
        subject=row.title,
    )
    found += sound_findings(board, row.formats, row.music_version_id is not None)
    made = video_plan.made_shots(board)
    estimate: int | None = None
    currency: str | None = None
    if media is not None and media.video_routes:
        route = media.video_routes[0]
        estimate = 0
        for shot in made:
            estimate += media.video_cost(
                route, VideoRequest("estimate", video_plan.MASTER_ASPECT, shot.clip_seconds)
            )
            if _needs_still(shot) and media.routes:
                estimate += media.price(media.routes[0])
        if media.speech_routes:
            estimate += sum(
                media.speech_cost(media.speech_routes[0], len(" ".join(voices.sentences(line))))
                for _, line in video_plan.spoken_lines(board)
            )
        currency = media.currency
    spoken = video_plan.spoken_lines(board)
    voice = None
    named = board.narration.voice
    if (
        spoken
        and board.narration.language in voices.LANGUAGES
        and (named is None or voices.offered(named, board.narration.language))
    ):
        voice = await voice_for(session, row)
    return Review(found, video_plan.length(board), len(made), estimate, currency, voice)


def sound_findings(
    board: video_plan.Storyboard, formats: list[str], has_music: bool
) -> list[video_plan.Finding]:
    """What a trending Instagram sound means for the video: it is added in Instagram when
    posting, so the cut has no library music under it, and other platforms get no sound."""
    sound = board.platform_sound
    if sound is None:
        return []
    found = [
        video_plan.Finding(
            "add_sound_in_instagram",
            "advice",
            f"When you post the Reel, add the sound “{sound.title}” in Instagram. It is not "
            "in the video file: Instagram's licence covers it inside Instagram only.",
        )
    ]
    if has_music:
        found.append(
            video_plan.Finding(
                "music_left_out",
                "advice",
                "The music you picked is left out, so it does not play under the trending sound.",
            )
        )
    if "shorts" in formats:
        found.append(
            video_plan.Finding(
                "shorts_without_sound",
                "advice",
                "The YouTube Shorts size has no music: add a sound in the YouTube app when you "
                "post it.",
            )
        )
    return found


def _needs_still(shot: video_plan.Shot) -> bool:
    return shot.presenter or shot.use_product_picture or shot.logo_in_scene


async def make(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    brand_id: UUID,
    project_id: UUID,
    *,
    max_cost_nanos: int | None = None,
) -> VideoProject:
    """Starts making the video in every size it is planned for. Refused while a plan
    finding blocks it."""
    if media is None or not media.video_routes:
        raise ProblemError(503, "no_video_provider", "video generation is not turned on here")
    row = await session.get(VideoProject, project_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("video project")
    if row.status in OPEN_PROJECT:
        return row
    if row.status == "drafting":
        raise ProblemError(409, "being_planned", "wait until the AI has planned the video")
    found = await review(session, media, row)
    if video_plan.spoken_lines(board_of(row)) and not media.speech_routes:
        raise ProblemError(
            503, "no_voice_provider", "voice-overs are not turned on here; remove the voice lines"
        )
    stops = video_plan.blocks(found.findings)
    if stops:
        raise ProblemError(
            422,
            "plan_not_ready",
            "fix the plan first",
            {"findings": [f.code for f in stops]},
        )
    if row.presenter_id is not None:
        person = await get_presenter(session, brand_id, row.presenter_id)
        if person.status != "active":
            raise ProblemError(409, "presenter_archived", "this person is no longer used")
    row.status, row.make_count = "making", row.make_count + 1
    row.error_kind = row.error_detail = None
    row.max_cost_nanos = max_cost_nanos
    await _ensure_cuts(session, ctx, row)
    await session.flush()
    await outbox.emit(
        session,
        ctx,
        MAKE_REQUESTED,
        "video_project",
        row.id,
        {"run": row.make_count},
        brand_id=brand_id,
    )
    await audit.record(
        session,
        ctx,
        "video_project.make_requested",
        "video_project",
        row.id,
        {
            "brand_id": str(brand_id),
            "run": row.make_count,
            "formats": row.formats,
            "estimate_nanos": found.estimate_nanos,
            "max_cost_nanos": max_cost_nanos,
        },
    )
    return row


async def add_formats(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    project_id: UUID,
    formats: list[str],
) -> VideoProject:
    """Adds sizes to a made video: they are cut from the clips already made."""
    row = await session.get(VideoProject, project_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("video project")
    wanted = [f for f in _formats(formats) if f not in row.formats]
    if not wanted:
        return row
    row.formats = [*row.formats, *wanted]
    if row.status == "ready":
        row.status, row.make_count = "cutting", row.make_count + 1
        await _ensure_cuts(session, ctx, row)
        await session.flush()
        await outbox.emit(
            session, ctx, MAKE_REQUESTED, "video_project", row.id, {"run": row.make_count},
            brand_id=brand_id,
        )  # fmt: skip
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.sizes_added",
        "video_project",
        row.id,
        {"brand_id": str(brand_id), "formats": wanted},
    )
    return row


async def _ensure_cuts(session: AsyncSession, ctx: OrgContext, row: VideoProject) -> None:
    """One cut per size, each its own video asset; a size to cut again is queued."""
    have = {c.format: c for c in await cuts(session, row.id)}
    for fmt in row.formats:
        cut = have.get(fmt)
        if cut is None:
            asset = await generations.target(
                session, ctx, row.brand_id, None,
                f"{row.title} ({video_plan.FORMATS[fmt].label})", ["video-maker", fmt],
                kind="video",
            )  # fmt: skip
            session.add(
                VideoCut(
                    id=uuid7(),
                    organization_id=row.organization_id,
                    brand_id=row.brand_id,
                    project_id=row.id,
                    format=fmt,
                    status="queued",
                    asset_id=asset.id,
                )
            )
        elif row.status == "making" or cut.status != "ready":
            cut.status, cut.asset_version_id = "queued", None
            cut.error_kind = cut.error_detail = None
            cut.finished_at = None
    await session.flush()


# --- the workflow's steps -------------------------------------------------------------------


async def _locked(session: AsyncSession, project_id: UUID) -> VideoProject:
    row = await session.get(VideoProject, project_id, with_for_update=True)
    if row is None:
        raise not_found("video project")
    return row


async def _read(store: ObjectStore, version: AssetVersion, most: int) -> bytes:
    return await store.read(version.storage_key, most)


async def _version(session: AsyncSession, brand_id: UUID, version_id: str | None) -> AssetVersion:
    if version_id is None:
        raise ProblemError(409, "invalid_state", "a picture is missing")
    version = await session.get(AssetVersion, UUID(version_id))
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    if version.status == "duplicate" and version.duplicate_of_id is not None:
        kept = await session.get(AssetVersion, version.duplicate_of_id)
        if kept is not None:
            return kept
    return version


def _still_prompt(shot: video_plan.Shot, board: video_plan.Storyboard, person: str | None) -> str:
    parts = [shot.visual or ""]
    if shot.presenter and person:
        parts.append(f"The person from the reference pictures ({person}) is in the scene.")
    if shot.use_product_picture:
        parts.append("The product from the reference picture is the hero of the scene.")
    if shot.logo_in_scene:
        parts.append(
            "The brand's logo from the reference picture appears naturally in the scene, as "
            "part of it (on the packaging, a sign, a wall or a surface), lit like the scene."
        )
    parts.append(f"Mood: {board.feeling}." if board.feeling else "")
    parts.append(
        "A single frame of a vertical 9:16 video shot. Subject in the middle with calm space "
        "above and below. No added text, captions or watermarks."
    )
    return " ".join(p for p in parts if p)[:2000]


@dataclass(frozen=True)
class StillsDone:
    # Start pictures to verify before the clips are asked for.
    to_verify: list[UUID]
    status: str


async def stills(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway,
    store: ObjectStore,
    project_id: UUID,
) -> StillsDone:
    """Makes the start picture of each shot that shows the person, the product or the logo
    in its scene. Idempotent: a picture already made for the same request is reused."""
    row = await _locked(session, project_id)
    if row.status != "making":
        return StillsDone([], row.status)
    board = board_of(row)
    person: Presenter | None = None
    references: list[Reference] = []
    if row.presenter_id is not None:
        person = await get_presenter(session, row.brand_id, row.presenter_id)
        for vid in person.photo_version_ids:
            photo = await _version(session, row.brand_id, vid)
            data = await _read(store, photo, MAX_PICTURE_BYTES)
            references.append(Reference(data, photo.detected_type or "image/jpeg", "character"))
    product: Reference | None = None
    if row.product_version_id is not None:
        version = await _version(session, row.brand_id, str(row.product_version_id))
        product = Reference(
            await _read(store, version, MAX_PICTURE_BYTES),
            version.detected_type or "image/jpeg",
            "object",
        )
    logo: Reference | None = None
    logo_version = await _logo_version(session, row.brand_id)
    if logo_version is not None:
        logo = Reference(
            await _read(store, logo_version, MAX_PICTURE_BYTES),
            logo_version.detected_type or "image/png",
            "object",
        )
    plan = dict(row.shots or {})
    to_verify: list[UUID] = []
    who = person.description or person.name if person else None
    for shot in video_plan.made_shots(board):
        if not _needs_still(shot):
            continue
        refs = [*(references if shot.presenter else [])]
        if shot.use_product_picture and product is not None:
            refs.append(product)
        if shot.logo_in_scene and logo is not None:
            refs.append(logo)
        entry = dict(plan.get(shot.where) or {})
        request = ImageRequest(
            _still_prompt(shot, board, who), aspect_ratio=STILL_SIZE, references=tuple(refs)
        )
        try:
            made = await generations.generate_image(
                session, ctx, media, store, row.brand_id, request,
                asset_id=_uuid(plan.get("_stills_asset")),
                title=f"Shots for {row.title}", tags=["video-maker"],
            )  # fmt: skip
        except ProblemError as problem:
            if problem.code not in {"generation_unavailable", "generation_rejected"}:
                raise
            # No picture model takes reference pictures here: the shot starts from the
            # person's first photo or the product picture itself.
            entry["still_version_id"] = None
            entry["note"] = problem.code
            plan[shot.where] = entry
            continue
        plan["_stills_asset"] = str(made.asset.id)
        entry["still_version_id"] = str(made.version.id)
        entry.pop("note", None)
        plan[shot.where] = entry
        row.cost_nanos += made.cost_nanos
        if made.version.status == "verifying":
            to_verify.append(made.version.id)
    row.shots = plan
    await session.flush()
    return StillsDone(to_verify, row.status)


async def voice_overs(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway,
    store: ObjectStore,
    project_id: UUID,
) -> StillsDone:
    """Reads each shot's voice line aloud, every line in the same voice, kept as versions of
    one audio asset. Idempotent: a line already read the same way is reused."""
    row = await _locked(session, project_id)
    if row.status != "making":
        return StillsDone([], row.status)
    board = board_of(row)
    spoken = video_plan.spoken_lines(board)
    plan = dict(row.shots or {})
    if not spoken:
        for key, entry in plan.items():
            if not key.startswith("_") and isinstance(entry, dict):
                entry.pop("voice_version_id", None)
        row.shots = plan
        await session.flush()
        return StillsDone([], row.status)
    if not media.speech_routes:
        status = await fail(
            session, ctx, row.id, "no_voice_provider",
            'Voice-overs are not turned on here yet. Clear the "Said aloud" lines to make '
            "the video without a voice.",
        )  # fmt: skip
        return StillsDone([], status)
    voice = await voice_for(session, row)
    plan["_voice"], plan["_language"] = voice, board.narration.language
    to_verify: list[UUID] = []
    said = {where for where, _ in spoken}
    for where, line in spoken:
        entry = dict(plan.get(where) or {})
        made = await generations.generate_speech(
            session, ctx, media, store, row.brand_id, speech_request(board, voice, line),
            asset_id=_uuid(plan.get("_voice_asset")),
            title=f"Voice-over for {row.title}", tags=["video-maker", "voice-over"],
            max_cost_nanos=row.max_cost_nanos,
        )  # fmt: skip
        if not made.reused:
            plan["_voice_asset"] = str(made.asset.id)
        entry["voice_version_id"] = str(made.version.id)
        plan[where] = entry
        row.cost_nanos += made.cost_nanos
        if made.version.status == "verifying":
            to_verify.append(made.version.id)
    for key, entry in plan.items():
        if not key.startswith("_") and key not in said and isinstance(entry, dict):
            entry.pop("voice_version_id", None)
    row.shots = plan
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.voiced",
        "video_project",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "run": row.make_count,
            "voice": voice,
            "language": board.narration.language,
            "lines": len(spoken),
        },
    )
    return StillsDone(to_verify, row.status)


def _uuid(value: object) -> UUID | None:
    return UUID(str(value)) if value else None


def _start_for(
    shot: video_plan.Shot, entry: dict[str, Any], row: VideoProject, person: Presenter | None
) -> UUID | None:
    if entry.get("still_version_id"):
        return UUID(entry["still_version_id"])
    if shot.presenter and person is not None:
        return UUID(person.photo_version_ids[0])
    if shot.use_product_picture and row.product_version_id is not None:
        return row.product_version_id
    return None


async def clips(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway,
    project_id: UUID,
) -> str:
    """Asks for every shot's clip (or finds the one already made). Returns the status."""
    row = await _locked(session, project_id)
    if row.status != "making":
        return row.status
    board = board_of(row)
    person = (
        await get_presenter(session, row.brand_id, row.presenter_id) if row.presenter_id else None
    )
    who = (person.description or person.name) if person else None
    plan = dict(row.shots or {})
    for shot in video_plan.made_shots(board):
        entry = dict(plan.get(shot.where) or {})
        start = _start_for(shot, entry, row, person)
        if start is not None:
            start = (await _version(session, row.brand_id, str(start))).id
        try:
            asked = await videos.request_video(
                session, ctx, media, row.brand_id,
                prompt=video_plan.prompt_for(shot, board, person=who),
                aspect_ratio=video_plan.MASTER_ASPECT, seconds=shot.clip_seconds,
                resolution=CLIP_RESOLUTION, loop=False, start_version_id=start,
                asset_id=_uuid(plan.get("_clips_asset")),
                title=f"Clips for {row.title}", tags=["video-maker"],
                max_cost_nanos=row.max_cost_nanos,
            )  # fmt: skip
        except ProblemError as problem:
            where = video_plan.place_name(shot.where)
            return await fail(
                session,
                ctx,
                row.id,
                problem.code,
                f"{where[:1].upper()}{where[1:]}: {problem.title}",
            )
        plan["_clips_asset"] = str(asked.asset.id)
        entry["job_id"] = str(asked.job.id) if asked.job else None
        entry["clip_version_id"] = str(asked.version.id) if asked.version else None
        plan[shot.where] = entry
    row.shots = plan
    await session.flush()
    return row.status


@dataclass(frozen=True)
class ClipsState:
    waiting: int
    failed: str | None


async def clips_state(session: AsyncSession, project_id: UUID) -> ClipsState:
    """How many clips are still being made, or the first that failed."""
    row = await session.get(VideoProject, project_id)
    if row is None:
        raise not_found("video project")
    if row.status == "cutting":
        return ClipsState(0, None)
    plan = dict(row.shots or {})
    waiting = 0
    for shot in video_plan.made_shots(board_of(row)):
        entry = plan.get(shot.where) or {}
        if entry.get("clip_version_id"):
            continue
        job = await session.get(VideoJob, UUID(entry["job_id"])) if entry.get("job_id") else None
        if job is None:
            return ClipsState(0, f"{shot.where}: no clip was asked for")
        if job.status in OPEN_STATUSES:
            waiting += 1
            continue
        if job.status != "succeeded" or job.asset_version_id is None:
            return ClipsState(0, f"{shot.where}: {job.error_kind or job.status}")
        version = await session.get(AssetVersion, job.asset_version_id)
        if version is None or version.status not in {"stored", "duplicate"}:
            if version is not None and version.status == "verifying":
                waiting += 1
                continue
            return ClipsState(0, f"{shot.where}: the clip did not pass its checks")
    return ClipsState(waiting, None)


async def start_cutting(session: AsyncSession, ctx: OrgContext, project_id: UUID) -> list[str]:
    """Every clip is made: records them and the cost, and returns the sizes to cut."""
    row = await _locked(session, project_id)
    if row.status not in OPEN_PROJECT:
        return []
    plan = dict(row.shots or {})
    if row.status == "making":
        for shot in video_plan.made_shots(board_of(row)):
            entry = dict(plan.get(shot.where) or {})
            if not entry.get("clip_version_id") and entry.get("job_id"):
                job = await session.get(VideoJob, UUID(entry["job_id"]))
                if job is not None and job.asset_version_id is not None:
                    entry["clip_version_id"] = str(job.asset_version_id)
                    row.cost_nanos += job.cost_nanos
            plan[shot.where] = entry
        row.shots = plan
        row.status = "cutting"
        await session.flush()
    return [c.format for c in await cuts(session, row.id) if c.status in {"queued", "cutting"}]


@dataclass(frozen=True)
class CutMade:
    version_id: UUID | None
    status: str


async def cut(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    project_id: UUID,
    format_id: str,
) -> CutMade:
    """Cuts one size from the made clips and keeps it as a ``verifying`` version of the
    size's asset (run ``assets.verify`` after commit). Idempotent per run."""
    row = await _locked(session, project_id)
    target = await session.scalar(
        select(VideoCut)
        .where(VideoCut.project_id == row.id, VideoCut.format == format_id)
        .with_for_update()
    )
    if target is None:
        raise not_found("video cut")
    if target.status == "ready" or row.status != "cutting":
        return CutMade(target.asset_version_id, target.status)
    if target.status == "cutting" and target.asset_version_id is None:
        # A retry after the version was kept: find it by its run.
        made = await session.scalar(
            select(AssetVersion).where(
                AssetVersion.asset_id == target.asset_id,
                AssetVersion.generation["video_project_run"].as_integer() == row.make_count,
            )
        )
        if made is not None:
            return CutMade(made.id, "cutting")
    board = board_of(row)
    plan = row.shots or {}
    data: dict[str, bytes] = {}
    for shot in video_plan.made_shots(board):
        version = await _version(session, row.brand_id, (plan.get(shot.where) or {}).get(
            "clip_version_id"))  # fmt: skip
        data[shot.where] = await _read(store, version, MAX_CLIP_BYTES)
    music = None
    # A trending sound is added in Instagram when posting: no library music under it.
    if row.music_version_id is not None and board.platform_sound is None:
        music = await _read(
            store, await _version(session, row.brand_id, str(row.music_version_id)), MAX_MUSIC_BYTES
        )
    logo_version = await _logo_version(session, row.brand_id) if board.ending.logo_reveal else None
    logo = await _read(store, logo_version, MAX_PICTURE_BYTES) if logo_version else None
    said: dict[str, bytes] = {}
    voice_ids: dict[str, str] = {}
    for where, _ in video_plan.spoken_lines(board):
        voice_id = (plan.get(where) or {}).get("voice_version_id")
        voice_version = await _version(session, row.brand_id, voice_id)
        if voice_version.status != "stored":
            raise ProblemError(409, "voice_not_ready", f"{where}: the voice-over did not pass")
        said[where] = await _read(store, voice_version, MAX_VOICE_BYTES)
        voice_ids[where] = str(voice_version.id)
    target.status = "cutting"
    try:
        made_cut = await video_cut.cut(board, format_id, data, music, logo, said)
    except video_cut.CutError as exc:
        target.status, target.error_kind = "failed", exc.code[:40]
        target.error_detail, target.finished_at = exc.detail or None, datetime.now(UTC)
        await session.flush()
        return CutMade(None, "failed")
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == target.asset_id)
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    inputs = {
        "storyboard": row.storyboard,
        "format": format_id,
        "clips": {k: (v or {}).get("clip_version_id") for k, v in sorted(plan.items())
                  if not k.startswith("_")},
        "music_version_id": str(row.music_version_id) if row.music_version_id else None,
        "logo_version_id": str(logo_version.id) if logo_version else None,
        **({"voices": voice_ids} if voice_ids else {}),
    }  # fmt: skip
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=row.brand_id,
        asset_id=target.asset_id,
        version=(last or 0) + 1,
        origin="rendered",
        status="verifying",
        filename=f"{format_id}-{version_id.hex[-8:]}.mp4",
        declared_type="video/mp4",
        size_bytes=len(made_cut.content),
        storage_key=assets.storage_key(ctx.org_id, row.brand_id, target.asset_id, version_id),
        similar_to=[],
        generation={
            "renderer": "video_maker@1",
            "video_project_id": str(row.id),
            "video_project_run": row.make_count,
            "format": format_id,
            "width": made_cut.width,
            "height": made_cut.height,
            "duration_ms": made_cut.duration_ms,
            "ai_made": True,
            "presenter_id": str(row.presenter_id) if row.presenter_id else None,
            **(
                {"voice": plan.get("_voice"), "language": plan.get("_language")}
                if voice_ids
                else {}
            ),
            "inputs_hash": hashlib.sha256(
                json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        },
        cost_nanos=0,
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, made_cut.content, "video/mp4")
    await audit.record(
        session,
        ctx,
        "asset_version.rendered",
        "asset_version",
        version.id,
        {
            "brand_id": str(row.brand_id),
            "asset_id": str(target.asset_id),
            "video_project_id": str(row.id),
            "format": format_id,
        },
    )
    if target.asset_id not in await licences.current(session, [target.asset_id]):
        await licences.record(
            session,
            ctx,
            row.brand_id,
            target.asset_id,
            licences.Terms(
                basis="owned",
                terms=(
                    "Cut by the video maker from AI-made clips (each under its provider's "
                    "terms), AI voice-overs and the brand's own music, logo and pictures; their "
                    "licences apply. "
                    "Mark it as AI-made where the platform asks."
                ),
            ),
        )
    return CutMade(version.id, "cutting")


async def cut_kept(
    session: AsyncSession, ctx: OrgContext, project_id: UUID, format_id: str, version_id: UUID
) -> str:
    """After the cut's checks: the size is ready, or failed with the checks' reason."""
    target = await session.scalar(
        select(VideoCut)
        .where(VideoCut.project_id == project_id, VideoCut.format == format_id)
        .with_for_update()
    )
    if target is None:
        raise not_found("video cut")
    if target.status in {"ready", "failed"}:
        return target.status
    version = await session.get(AssetVersion, version_id)
    if version is not None and version.status == "duplicate" and version.duplicate_of_id:
        version = await session.get(AssetVersion, version.duplicate_of_id)
    if version is None or version.status != "stored":
        target.status, target.error_kind = "failed", "checks_failed"
        target.error_detail = version.status_reason if version else None
    else:
        target.status, target.asset_version_id = "ready", version.id
    target.finished_at = datetime.now(UTC)
    await session.flush()
    return target.status


async def finish(session: AsyncSession, ctx: OrgContext, project_id: UUID) -> str:
    """Ends the run: ready when every size is, else failed naming the first that is not."""
    row = await _locked(session, project_id)
    if row.status not in OPEN_PROJECT:
        return row.status
    every = [c for c in await cuts(session, row.id) if c.format in row.formats]
    bad = next((c for c in every if c.status != "ready"), None)
    if bad is not None:
        return await fail(session, ctx, row.id, bad.error_kind or "cut_failed", cut_failure(bad))
    row.status, row.made_at = "ready", datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.made",
        "video_project",
        row.id,
        {"brand_id": str(row.brand_id), "run": row.make_count, "cost_nanos": row.cost_nanos},
    )
    return row.status


# Why a size could not be cut, in words a person reads on the video's page (the codes
# come from video_cut and cut_kept).
CUT_FAILURES: Final[dict[str, str]] = {
    "clip_unreadable": "one of the made clips could not be read",
    "nothing_to_show": "a shot had no clip or picture to show",
    "music_unreadable": "the music file could not be read; choose another one",
    "voice_unreadable": "the voice-over could not be read",
    "logo_unreadable": "the brand's logo file could not be read; upload it again",
    "cut_too_large": "the finished video was larger than a file may be; make it shorter",
    "cut_timeout": "cutting it took too long",
    "cut_crashed": "the video cutter stopped",
    "checks_failed": "the finished video did not pass the file checks",
}


def cut_failure(cut: VideoCut) -> str:
    """One sentence on why this size did not finish."""
    label = video_plan.FORMATS[cut.format].label if cut.format in video_plan.FORMATS else cut.format
    why = CUT_FAILURES.get(cut.error_kind or "", "it could not be cut")
    return f"The {label} size could not be made: {why}."


async def fail(
    session: AsyncSession, ctx: OrgContext, project_id: UUID, kind: str, detail: str | None
) -> str:
    row = await _locked(session, project_id)
    if row.status not in OPEN_PROJECT:
        return row.status
    row.status, row.error_kind = "failed", kind[:40]
    row.error_detail = (detail or "")[:600] or None
    for c in await cuts(session, row.id):
        if c.status in {"queued", "cutting"}:
            c.status, c.error_kind, c.finished_at = "failed", "not_made", datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_project.failed",
        "video_project",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.error_kind, "detail": row.error_detail},
    )
    return row.status
