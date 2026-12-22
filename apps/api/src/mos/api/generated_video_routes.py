"""Generated videos (OD-16, Luma Ray2 on Amazon Bedrock): ask for a clip and follow its job
(``mos.creative.videos``)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.creative_routes import AssetOut, AssetVersionOut, Tag, _one
from mos.api.deps import BrandScope, Maker, Media, brand_scope
from mos.brand import style
from mos.core.db import tenant_session
from mos.creative import brand_card, videos
from mos.creative.models import MAX_TAGS
from mos.creative.video_models import JOB_STATUSES, VideoJob
from mos.model_gateway import media_choices
from mos.model_gateway.media import MAX_PROMPT, MediaGateway
from mos.plans import price_list

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["assets"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
JobStatus = Literal[
    "queued", "running", "succeeded", "failed", "rejected", "unavailable", "over_budget"
]
assert set(JOB_STATUSES) == set(JobStatus.__args__)  # type: ignore[attr-defined]  # noqa: S101


class VideoGenerationIn(BaseModel):
    """A new version of the video asset ``asset_id``, or the first of a new asset named
    ``title``. The same request on the same model returns the version already made (or
    the job already making it), at no extra cost."""

    model_config = ConfigDict(extra="forbid")
    asset_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT)
    aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4", "21:9", "9:21"] = "16:9"
    seconds: Literal[5, 9] = 5
    resolution: Literal["540p", "720p"] = "720p"
    loop: bool = False
    start_version_id: UUID | None = Field(
        default=None,
        description="A stored JPEG or PNG version of the brand (512 to 4096 pixels a side) "
        "to start the video from.",
    )
    max_cost_minor: int | None = Field(
        default=None, gt=0, description="The most this video may cost, in US cents."
    )
    # Optional so callers need not send it: left out or null means yes.
    brand_look: bool | None = Field(
        default=None, description="Add the brand's look (GET /style) to the prompt."
    )
    model: str | None = Field(
        default=None,
        max_length=40,
        description="A video choice from GET /media-models: it sets the resolution and what "
        "the video costs; left out, every model in the usual order at the resolution's price.",
    )


class VideoJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_id: UUID
    status: JobStatus
    request: dict[str, Any]
    provider: str | None
    model: str | None
    cost_nanos: int = Field(
        description="What the video costs once made; billed only when it is made."
    )
    currency: str
    price_version: int | None
    error_kind: str | None
    error_detail: str | None
    asset_version_id: UUID | None
    requested_by_type: str
    requested_by_id: UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class VideoGenerationOut(BaseModel):
    asset: AssetOut
    job: VideoJobOut | None = Field(description="The job making the video; none when reused.")
    version: AssetVersionOut | None = Field(description="The version kept, when reused.")
    reused: bool = Field(
        description="An earlier version, or a job still running, for the same request."
    )


@router.post("/assets/videos", response_model=VideoGenerationOut, status_code=202)
async def generate_video(
    body: VideoGenerationIn, s: Write, maker: Maker, media: Media
) -> VideoGenerationOut:
    """Asks for a video (202): follow ``job`` until it ends; a made video becomes a version
    of the asset that goes through the upload checks. 503 ``no_video_provider`` where
    video is not turned on; 422 ``start_frame_unusable``, ``title_required``,
    ``kind_not_generated``; 409 ``asset_archived``. Quotas and the spend limit are checked
    when the job starts (it then ends ``over_budget``)."""
    async with tenant_session(s.ctx, maker) as session:
        prompt = body.prompt
        if body.brand_look is not False:
            look = (await brand_card.load(session, s.brand_id)).look
            prompt = style.with_look(prompt, look, MAX_PROMPT)
        asked = await videos.request_video(
            session,
            s.ctx,
            media,
            s.brand_id,
            prompt=prompt,
            aspect_ratio=body.aspect_ratio,
            seconds=body.seconds,
            resolution=body.resolution,
            loop=body.loop,
            start_version_id=body.start_version_id,
            asset_id=body.asset_id,
            title=body.title,
            tags=body.tags,
            max_cost_nanos=None if body.max_cost_minor is None else body.max_cost_minor * 10**7,
            choice=body.model,
        )
        return VideoGenerationOut(
            asset=await _one(session, asked.asset),
            job=VideoJobOut.model_validate(asked.job) if asked.job else None,
            version=AssetVersionOut.model_validate(asked.version) if asked.version else None,
            reused=asked.reused,
        )


@router.get("/video-jobs", response_model=list[VideoJobOut])
async def list_video_jobs(
    s: Read,
    maker: Maker,
    status: JobStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=videos.MAX_LIST)] = 50,
) -> list[VideoJob]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return await videos.list_jobs(session, s.brand_id, status=status, limit=limit)


@router.get("/video-jobs/{job_id}", response_model=VideoJobOut)
async def get_video_job(job_id: UUID, s: Read, maker: Maker) -> VideoJob:
    async with tenant_session(s.ctx, maker) as session:
        return await videos.get_job(session, s.brand_id, job_id)


class MediaModelOut(BaseModel):
    key: str
    kind: Literal["picture", "video"]
    effort: Literal["fast", "standard", "best"]
    label: str = Field(description='The effort level in words: "Fast", "Standard", "Best".')
    models: list[str] = Field(description="The models behind it, in the order they are tried.")
    credits: int = Field(description="Credits for a picture, or for each started 5 seconds.")
    credits_per: Literal["picture", "5 seconds"]
    quality: str = Field(description="What to expect, in plain words (not a measured score).")
    speed: str
    takes_pictures: bool = Field(description="Whether it works from pictures the person adds.")
    resolution: Literal["540p", "720p"] | None
    default: bool = Field(description="The one picked when the person picks none.")


@router.get("/media-models", response_model=list[MediaModelOut])
async def list_media_models(s: Read, media: Media) -> list[MediaModelOut]:
    """The picture and video models a person may pick here, each an effort level with its
    credits from the price list and what to expect. Empty where no media provider is set."""
    del s
    if media is None:
        return []
    actions = price_list.load().actions
    offered = media.choices()
    out: list[MediaModelOut] = []
    for kind in ("picture", "video"):
        # Credits rise with the effort: a level both worse and dearer is not offered.
        mine = media_choices.worth_offering(
            [c for c in offered if c.kind == kind], lambda c: actions[c.action]
        )
        default = next(
            (c.key for c in mine if c.key == media_choices.DEFAULT[kind]),
            mine[0].key if mine else None,
        )
        out += [
            MediaModelOut(
                key=c.key,
                kind=c.kind,
                effort=c.effort,
                label=c.label,
                models=[
                    media_choices.MODEL_NAMES.get(m, m)
                    for m in c.models
                    if m in media_choices.MODEL_NAMES and _routed(media, c.kind, m)
                ],
                credits=actions[c.action],
                credits_per="picture" if c.kind == "picture" else "5 seconds",
                quality=c.quality,
                speed=c.speed,
                takes_pictures=c.takes_pictures,
                resolution=c.resolution,
                default=c.key == default,
            )
            for c in mine
        ]
    return out


def _routed(media: MediaGateway, kind: str, model: str) -> bool:
    routes = media.routes if kind == "picture" else media.video_routes
    return any(r.model == model for r in routes)
