"""Generated videos (OD-16: Luma Ray2 on Amazon Bedrock): a person describes a short clip,
optionally from one of the brand's images as its first frame, and it becomes a new version
of a video asset.

A video takes minutes, so a request is a ``video_job`` and the ``VideoGeneration``
workflow does the rest (started from the outbox event ``creative.video_requested``):

1. ``start``: the media gateway starts the provider's job under the job's id as its
   idempotency token, within the organization's quotas counting the videos still being
   made, and the request's spend limit;
2. the workflow checks the job until it ends (``state``);
3. ``finish``: the MP4 is copied into the asset store as a version that goes through the
   upload checks (type, malware scan, hash, size and length), with its generation record
   and cost; the video is billed in the model ledger only now; a new asset gets a
   ``generated`` licence naming the provider; or ``fail`` records why it ended;
4. the provider's copy is deleted.

The request is keyed like an image's (``inputs_hash``): when the brand keeps a generated
version with that key it is returned (``reused``), and while a job with that key is open
the same job is returned. Nothing is made or paid for twice.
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
from mos.creative import assets, generations, licences
from mos.creative.models import AssetVersion, CreativeAsset
from mos.creative.video_models import OPEN_STATUSES, VideoJob
from mos.model_gateway import media_choices, quota
from mos.model_gateway.media import (
    KEYFRAME_MAX_SIDE,
    KEYFRAME_MIN_SIDE,
    KEYFRAME_TYPES,
    MAX_SPEECH_TRACK_BYTES,
    SPEECH_TRACK_TYPES,
    Keyframe,
    MediaGateway,
    MediaRoute,
    SpeechTrack,
    VideoJobState,
    VideoRequest,
    VideoResolution,
    VideoStart,
)
from mos.model_gateway.media_choices import MediaChoice
from mos.outbox import service as outbox

REQUESTED: Final = "creative.video_requested"
# A generated clip may be larger than an upload.
MAX_VIDEO_BYTES: Final = 200 * 1024 * 1024
MAX_LIST: Final = 100


def inputs_hash(
    route: MediaRoute,
    request: dict[str, Any],
    start_sha256: str | None,
    speech_sha256: str | None = None,
) -> str:
    """The key of a video request: the same key asks for the same video. A talking clip's
    key also holds its voice (a clip without one keeps the key it always had)."""
    fields: dict[str, Any] = {
        "provider": route.provider,
        "model": route.model,
        "prompt": request["prompt"],
        "aspect_ratio": request["aspect_ratio"],
        "seconds": request["seconds"],
        "resolution": request["resolution"],
        "loop": request["loop"],
        "start_frame_sha256": start_sha256,
    }
    if speech_sha256 is not None:
        fields["speech_sha256"] = speech_sha256
    canonical = json.dumps(
        fields,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Requested:
    asset: CreativeAsset
    # The job making the video, or None when a kept version was returned.
    job: VideoJob | None
    version: AssetVersion | None
    reused: bool


def _media(media: MediaGateway | None, talking: bool = False) -> MediaGateway:
    if talking:
        if media is None or not media.talking_routes:
            raise ProblemError(
                503, "no_talking_provider", "talking clips are not turned on here yet"
            )
        return media
    if media is None or not media.video_routes:
        raise ProblemError(503, "no_video_provider", "video generation is not turned on here")
    return media


async def _speech(
    session: AsyncSession, brand_id: UUID, version_id: UUID | None
) -> AssetVersion | None:
    """A talking clip's voice: a stored WAV of the brand."""
    if version_id is None:
        return None
    version = await session.get(AssetVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise not_found("asset version")
    if (
        version.status != "stored"
        or version.detected_type not in SPEECH_TRACK_TYPES
        or version.size_bytes > MAX_SPEECH_TRACK_BYTES
    ):
        raise ProblemError(
            422, "speech_unusable", "the voice is a stored WAV file of 20 MB or less"
        )
    return version


async def _start_frame(
    session: AsyncSession, brand_id: UUID, version_id: UUID | None
) -> AssetVersion | None:
    if version_id is None:
        return None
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
    )
    if not usable:
        raise ProblemError(
            422,
            "start_frame_unusable",
            f"the first frame is a stored JPEG or PNG of {KEYFRAME_MIN_SIDE} to "
            f"{KEYFRAME_MAX_SIDE} pixels a side",
        )
    return version


async def request_video(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    brand_id: UUID,
    *,
    prompt: str,
    aspect_ratio: str,
    seconds: int,
    resolution: VideoResolution,
    loop: bool,
    start_version_id: UUID | None = None,
    asset_id: UUID | None = None,
    title: str | None = None,
    tags: list[str] | None = None,
    max_cost_nanos: int | None = None,
    choice: str | None = None,
    speech_version_id: UUID | None = None,
) -> Requested:
    """``choice``: the model a person picked (``mos.model_gateway.media_choices``); it sets
    the resolution and what the video costs. ``speech_version_id``: a talking clip, the
    person in the start frame saying this WAV (ADR-045); it needs a start frame and takes
    no model choice."""
    talking = speech_version_id is not None
    gateway = _media(media, talking)
    if talking and choice is not None:
        raise ProblemError(422, "validation_failed", "a talking clip has no model choice")
    picked = generations.picked_choice(gateway, choice, "video")
    if picked is not None and picked.resolution is not None:
        resolution = picked.resolution
    try:
        VideoRequest(
            prompt, aspect_ratio, seconds, resolution, loop,
            speech=SpeechTrack(b"RIFF") if talking else None,
        )  # fmt: skip
    except ValueError as exc:
        raise ProblemError(422, "validation_failed", str(exc)) from None
    start = await _start_frame(session, brand_id, start_version_id)
    if talking and start is None:
        raise ProblemError(422, "validation_failed", "a talking clip starts from a picture")
    speech = await _speech(session, brand_id, speech_version_id)
    request = {
        "prompt": prompt,
        "aspect_ratio": aspect_ratio,
        "seconds": seconds,
        "resolution": resolution,
        "loop": loop,
        "start_version_id": str(start.id) if start else None,
    }
    if speech is not None:
        request["speech_version_id"] = str(speech.id)
    if picked is not None:
        request["choice"] = picked.key
    sha = start.sha256 if start else None
    speech_sha = speech.sha256 if speech is not None else None
    routes = (
        list(gateway.talking_routes)
        if talking
        else gateway.chosen(list(gateway.video_routes), picked)
    )
    keys = [inputs_hash(r, request, sha, speech_sha) for r in routes]
    kept = await generations.kept_version(session, brand_id, keys)
    if kept is not None:
        asset = await session.get(CreativeAsset, kept.asset_id)
        if asset is None:
            raise not_found("asset")
        await audit.record(
            session,
            ctx,
            "asset_version.generation_reused",
            "asset_version",
            kept.id,
            {"brand_id": str(brand_id), "inputs_hash": (kept.generation or {}).get("inputs_hash")},
        )
        return Requested(asset, None, kept, True)
    open_job = await session.scalar(
        select(VideoJob).where(
            VideoJob.brand_id == brand_id,
            VideoJob.inputs_hash.in_(keys),
            VideoJob.status.in_(OPEN_STATUSES),
        )
    )
    if open_job is not None:
        asset = await session.get(CreativeAsset, open_job.asset_id)
        if asset is None:
            raise not_found("asset")
        return Requested(asset, open_job, None, True)
    asset = await generations.target(
        session, ctx, brand_id, asset_id, title, tags or [], kind="video"
    )
    actor_type, actor_id = assets.actor(ctx)
    job = VideoJob(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        status="queued",
        request=request,
        inputs_hash=keys[0],
        max_cost_nanos=max_cost_nanos,
        start_attempts=0,
        cost_nanos=0,
        currency=gateway.currency,
        requested_by_type=actor_type,
        requested_by_id=actor_id,
    )
    session.add(job)
    await session.flush()
    await outbox.emit(session, ctx, REQUESTED, "video_job", job.id, {}, brand_id=brand_id)
    await audit.record(
        session,
        ctx,
        "video_job.requested",
        "video_job",
        job.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "seconds": seconds,
            "resolution": resolution,
            "start_version_id": request["start_version_id"],
            "speech_version_id": request.get("speech_version_id"),
            "max_cost_nanos": max_cost_nanos,
        },
    )
    return Requested(asset, job, None, False)


async def get_job(session: AsyncSession, brand_id: UUID, job_id: UUID) -> VideoJob:
    job = await session.get(VideoJob, job_id)
    if job is None or job.brand_id != brand_id:
        raise not_found("video job")
    return job


async def list_jobs(
    session: AsyncSession, brand_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[VideoJob]:
    query = select(VideoJob).where(VideoJob.brand_id == brand_id)
    if status is not None:
        query = query.where(VideoJob.status == status)
    rows = await session.scalars(
        query.order_by(VideoJob.created_at.desc(), VideoJob.id.desc()).limit(min(limit, MAX_LIST))
    )
    return list(rows)


# --- the workflow's steps -------------------------------------------------------------------


@dataclass(frozen=True)
class Started:
    status: str  # running, or how the job ended
    provider: str | None = None
    model: str | None = None
    provider_job: str | None = None


def _video_request(
    job: VideoJob, start_frame: Keyframe | None, speech: SpeechTrack | None = None
) -> VideoRequest:
    r = job.request
    if speech is None and r.get("speech_version_id"):
        # Billing a finished talking clip needs only its length: the voice is not read again.
        speech = SpeechTrack(b"RIFF")
    return VideoRequest(
        r["prompt"], r["aspect_ratio"], int(r["seconds"]), r["resolution"], bool(r["loop"]),
        start_frame, speech,
    )  # fmt: skip


def _choice_of(job: VideoJob) -> MediaChoice | None:
    key = job.request.get("choice")
    return media_choices.BY_KEY.get(key) if isinstance(key, str) else None


async def _locked(session: AsyncSession, job_id: UUID) -> VideoJob:
    job = await session.get(VideoJob, job_id, with_for_update=True)
    if job is None:
        raise not_found("video job")
    return job


async def start(
    session: AsyncSession, ctx: OrgContext, media: MediaGateway, store: ObjectStore, job_id: UUID
) -> Started:
    """Starts the provider's job once; a retry after it started returns the same job."""
    job = await _locked(session, job_id)
    if job.status != "queued":
        return Started(job.status, job.provider, job.model, job.provider_job)
    frame: Keyframe | None = None
    start_id = job.request.get("start_version_id")
    if start_id is not None:
        version = await session.get(AssetVersion, UUID(start_id))
        if version is None or version.status != "stored" or version.detected_type is None:
            return Started(await _end(session, ctx, job, "failed", "start_frame_gone", ""))
        data = await store.read(version.storage_key, MAX_VIDEO_BYTES)
        frame = Keyframe(data, version.detected_type, version.width or 0, version.height or 0)
    speech: SpeechTrack | None = None
    speech_id = job.request.get("speech_version_id")
    if speech_id is not None:
        voice = await session.get(AssetVersion, UUID(speech_id))
        if voice is None or voice.status != "stored" or voice.detected_type is None:
            return Started(await _end(session, ctx, job, "failed", "speech_gone", ""))
        speech = SpeechTrack(
            await store.read(voice.storage_key, MAX_SPEECH_TRACK_BYTES), voice.detected_type
        )
    pending = await session.scalar(
        select(func.coalesce(func.sum(VideoJob.cost_nanos), 0)).where(VideoJob.status == "running")
    )
    try:
        started: VideoStart = await media.start_video(
            session,
            ctx,
            _video_request(job, frame, speech),
            token=str(job.id),
            brand_id=job.brand_id,
            max_cost_nanos=job.max_cost_nanos,
            pending_nanos=int(pending or 0),
            choice=_choice_of(job),
        )
    except quota.QuotaExceededError as exc:
        return Started(
            await _end(session, ctx, job, "over_budget", "quota_exceeded", exc.status.period)
        )
    except ProblemError as exc:
        if exc.code != "credits_exhausted":
            raise
        # The plan's credits cannot pay for it: the job ends, nothing was started.
        return Started(await _end(session, ctx, job, "over_budget", "credits_exhausted", ""))
    job.generation_id, job.start_attempts = started.generation_id, started.attempts
    job.price_version = media.price_version
    if started.status != "started" or started.route is None or started.job is None:
        return Started(
            await _end(session, ctx, job, started.status, started.error or started.status, "")
        )
    job.status, job.started_at = "running", datetime.now(UTC)
    job.provider, job.model = started.route.provider, started.route.model
    job.provider_job, job.cost_nanos = started.job, started.cost_nanos
    await session.flush()
    await audit.record(
        session,
        ctx,
        "video_job.started",
        "video_job",
        job.id,
        {"provider": job.provider, "model": job.model, "cost_nanos": job.cost_nanos},
    )
    return Started("running", job.provider, job.model, job.provider_job)


async def state(media: MediaGateway, started: Started) -> VideoJobState:
    if not (started.provider and started.model and started.provider_job):
        raise ProblemError(409, "invalid_state", "the video job has not started")
    return await media.video_state(
        MediaRoute(started.provider, started.model), started.provider_job
    )


def _started(job: VideoJob) -> VideoStart:
    if not (job.provider and job.model and job.generation_id):
        raise ProblemError(409, "invalid_state", "the video job has not started")
    return VideoStart(
        job.generation_id, MediaRoute(job.provider, job.model), job.provider_job,
        job.start_attempts, job.cost_nanos, "started",
    )  # fmt: skip


async def finish(
    session: AsyncSession, ctx: OrgContext, media: MediaGateway, store: ObjectStore, job_id: UUID
) -> UUID:
    """Keeps the made video as a ``verifying`` version of the job's asset and bills it.
    Returns the version (the same one on a retry); run ``assets.verify`` after commit."""
    job = await _locked(session, job_id)
    if job.status == "succeeded" and job.asset_version_id is not None:
        return job.asset_version_id
    if job.status != "running" or job.provider_job is None:
        raise ProblemError(409, "invalid_state", f"video job is {job.status}")
    begun = _started(job)
    if begun.route is None:
        raise ProblemError(409, "invalid_state", "the video job has not started")
    made = await media.fetch_video(begun.route, job.provider_job, MAX_VIDEO_BYTES)
    if made.mime != "video/mp4":
        raise ProblemError(502, "unexpected_media", f"the provider returned {made.mime}")
    request = _video_request(job, None)
    # The video maker asks for every shot's clip as a version of one asset, and their
    # jobs finish at the same time: the asset's row is locked first so two of them never
    # take the same version number (uq_asset_version_asset_id_version).
    await session.get(CreativeAsset, job.asset_id, with_for_update=True)
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == job.asset_id)
    )
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=job.brand_id,
        asset_id=job.asset_id,
        version=(last or 0) + 1,
        origin="generated",
        status="verifying",
        filename=f"generated-{version_id.hex[-8:]}.mp4",
        declared_type="video/mp4",
        size_bytes=len(made.content),
        storage_key=assets.storage_key(ctx.org_id, job.brand_id, job.asset_id, version_id),
        similar_to=[],
        generation={
            "provider": begun.route.provider,
            "model": begun.route.model,
            **{
                k: job.request[k]
                for k in ("prompt", "aspect_ratio", "seconds", "resolution", "loop")
            },
            "start_version_id": job.request.get("start_version_id"),
            "speech_version_id": job.request.get("speech_version_id"),
            "inputs_hash": job.inputs_hash,
            "generation_id": str(job.generation_id),
            "video_job_id": str(job.id),
            "provider_request_id": made.provider_request_id,
            "price_version": job.price_version,
            "currency": job.currency,
        },
        cost_nanos=job.cost_nanos,
        scan_status="pending",
        created_by_type=job.requested_by_type,
        created_by_id=job.requested_by_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, made.content, made.mime)
    await media.finish_video(
        session, ctx, begun, request, succeeded=True, brand_id=job.brand_id,
        provider_request_id=made.provider_request_id,
    )  # fmt: skip
    job.status, job.asset_version_id, job.finished_at = "succeeded", version.id, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "asset_version.generated",
        "asset_version",
        version.id,
        {
            "brand_id": str(job.brand_id),
            "asset_id": str(job.asset_id),
            "version": version.version,
            "provider": begun.route.provider,
            "model": begun.route.model,
            "generation_id": str(job.generation_id),
            "video_job_id": str(job.id),
            "cost_nanos": job.cost_nanos,
            "currency": job.currency,
        },
    )
    if job.asset_id not in await licences.current(session, [job.asset_id]):
        await licences.record(
            session,
            ctx,
            job.brand_id,
            job.asset_id,
            licences.Terms(
                basis="generated",
                licensor=f"{begun.route.provider} ({begun.route.model})",
                terms=media.terms(begun.route),
            ),
        )
    return version.id


async def fail(
    session: AsyncSession,
    ctx: OrgContext,
    media: MediaGateway | None,
    job_id: UUID,
    kind: str,
    detail: str | None,
) -> str:
    """Ends an open job as failed with the reason; a started one gets its ledger row at
    no cost. Does nothing to a job that already ended."""
    job = await _locked(session, job_id)
    if job.status not in OPEN_STATUSES:
        return job.status
    if job.status == "running" and media is not None:
        await media.finish_video(
            session, ctx, _started(job), _video_request(job, None), succeeded=False,
            brand_id=job.brand_id, error=(kind, detail or ""),
        )  # fmt: skip
        job.cost_nanos = 0
    return await _end(session, ctx, job, "failed", kind, detail or "")


async def _end(
    session: AsyncSession, ctx: OrgContext, job: VideoJob, status: str, kind: str, detail: str
) -> str:
    job.status, job.finished_at = status, datetime.now(UTC)
    job.error_kind, job.error_detail = kind[:40], (detail[:300] or None)
    if status != "running":
        job.cost_nanos = 0 if job.asset_version_id is None else job.cost_nanos
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"video_job.{status}",
        "video_job",
        job.id,
        {"reason": job.error_kind, "detail": job.error_detail},
    )
    await _archive_if_nothing_made(session, ctx, job)
    return status


async def _archive_if_nothing_made(session: AsyncSession, ctx: OrgContext, job: VideoJob) -> None:
    """A new video asset whose only job ended without a video (failed, refused, provider not
    available, over budget) has nothing in it: it is archived, so the library shows no empty
    card. The job's outcome stays in the list of videos. An asset with a file, or with
    another video still being made, stays as it is, and so does the video maker's clips
    asset, which its next try adds to."""
    if job.asset_version_id is not None:
        return
    has_file = await session.scalar(
        select(AssetVersion.id).where(
            AssetVersion.asset_id == job.asset_id,
            AssetVersion.status.in_(("stored", "awaiting_upload", "verifying")),
        )
    )
    other_job = await session.scalar(
        select(VideoJob.id).where(
            VideoJob.asset_id == job.asset_id,
            VideoJob.id != job.id,
            VideoJob.status.in_(OPEN_STATUSES),
        )
    )
    asset = await session.get(CreativeAsset, job.asset_id)
    if asset is None or asset.status != "active" or "video-maker" in asset.tags:
        return
    if has_file is None and other_job is None:
        await assets.set_status(session, ctx, job.brand_id, job.asset_id, "archived")
