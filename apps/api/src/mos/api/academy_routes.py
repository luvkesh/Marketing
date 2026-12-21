"""The Academy (``mos.academy``): the course with each lesson's video, the explainer videos,
and what the signed-in person has finished. Reading needs ``brand.read``; a person marks
only their own progress."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from mos.academy import course
from mos.academy import service as progress
from mos.academy.videos import LANGUAGE_NAMES, GuideVideos, Manifest
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/academy", tags=["academy"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]


def get_guide_videos(request: Request) -> GuideVideos:
    videos: GuideVideos | None = getattr(request.app.state, "guide_videos", None)
    if videos is None:
        videos = GuideVideos.from_settings(request.app.state.settings)
        request.app.state.guide_videos = videos
    return videos


Videos = Annotated[GuideVideos, Depends(get_guide_videos)]


class VideoSummary(BaseModel):
    id: str
    kind: str
    title: dict[str, str]
    summary: dict[str, str]
    languages: list[str]
    seconds: dict[str, float]
    built_at: str | None
    poster_url: str | None


class LessonOut(BaseModel):
    id: str
    title: str
    summary: str
    try_segment: str
    level: str
    tags: list[str]
    video: VideoSummary | None
    finished_at: datetime | None


class ModuleOut(BaseModel):
    id: str
    title: str
    summary: str
    icon: str
    lessons: list[LessonOut]


class TagOut(BaseModel):
    id: str
    label: str
    aliases: list[str]


class PathOut(BaseModel):
    id: str
    title: str
    summary: str
    lessons: list[str]


class GuideOut(BaseModel):
    item: str
    video: VideoSummary
    finished_at: datetime | None


class AcademyOut(BaseModel):
    modules: list[ModuleOut]
    levels: list[str]
    tags: list[TagOut]
    paths: list[PathOut]
    guides: list[GuideOut]
    finished: int
    total: int
    # Why no video can be shown yet: not_set_up, unreachable, or null.
    videos_unavailable: str | None


class TrackOut(BaseModel):
    language: str
    name: str
    video_url: str
    captions_url: str
    chapters_url: str
    seconds: float


class ChapterOut(BaseModel):
    title: dict[str, str]
    start: dict[str, float]


class VideoOut(BaseModel):
    summary: VideoSummary
    tracks: list[TrackOut]
    chapters: list[ChapterOut]


class FinishedOut(BaseModel):
    item: str
    finished_at: datetime | None


async def _summary(videos: GuideVideos, v: dict[str, Any]) -> VideoSummary:
    return VideoSummary(
        id=v["id"],
        kind=v.get("kind", "explainer"),
        title=v.get("title", {}),
        summary=v.get("summary", {}),
        languages=list(v.get("languages", [])),
        seconds=v.get("seconds", {}),
        built_at=v.get("built_at"),
        poster_url=await videos.link(f"{v['path']}/poster.jpg", "image/jpeg"),
    )


def _explainers(manifest: Manifest) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in manifest.videos.items() if v.get("kind") == "explainer"}


@router.get("", response_model=AcademyOut)
async def get_academy(s: Read, maker: Maker, videos: Videos) -> Any:
    """Every module and lesson in order, each with its video when it has been made, the
    explainer videos, and what this person has finished."""
    manifest = await videos.manifest()
    async with tenant_session(s.ctx, maker) as session:
        done = await progress.finished(session, s.ctx)
    modules = []
    for m in course.modules():
        lessons = []
        for lesson in m.lessons:
            v = manifest.videos.get(lesson.video_id)
            lessons.append(
                LessonOut(
                    id=lesson.id,
                    title=lesson.title,
                    summary=lesson.summary,
                    try_segment=lesson.try_segment,
                    level=lesson.level,
                    tags=list(lesson.tags),
                    video=await _summary(videos, v) if v else None,
                    finished_at=done.get(lesson.id),
                )
            )
        modules.append(
            ModuleOut(id=m.id, title=m.title, summary=m.summary, icon=m.icon, lessons=lessons)
        )
    guides = [
        GuideOut(
            item=f"video:{vid}",
            video=await _summary(videos, v),
            finished_at=done.get(f"video:{vid}"),
        )
        for vid, v in sorted(_explainers(manifest).items())
    ]
    items = course.lesson_ids() | {g.item for g in guides}
    outline = course.course()
    return AcademyOut(
        modules=modules,
        levels=list(course.LEVELS),
        tags=[TagOut(id=t.id, label=t.label, aliases=list(t.aliases)) for t in outline.tags],
        paths=[
            PathOut(id=p.id, title=p.title, summary=p.summary, lessons=list(p.lessons))
            for p in outline.paths
        ],
        guides=guides,
        finished=len(items & set(done)),
        total=len(items),
        videos_unavailable=manifest.unavailable,
    )


@router.get("/videos/{video_id}", response_model=VideoOut)
async def get_video(video_id: str, s: Read, videos: Videos) -> Any:
    """One video with a short-lived link per language to the film, its subtitles and its
    chapter marks. 404 until the video has been made."""
    _ = s
    v = (await videos.manifest()).videos.get(video_id)
    if v is None:
        raise not_found("video")
    path = v["path"]
    tracks = [
        TrackOut(
            language=lang,
            name=LANGUAGE_NAMES.get(lang, lang),
            video_url=await videos.link(f"{path}/{lang}.mp4", "video/mp4"),
            captions_url=await videos.link(f"{path}/{lang}.vtt", "text/vtt; charset=utf-8"),
            chapters_url=await videos.link(
                f"{path}/{lang}.chapters.vtt", "text/vtt; charset=utf-8"
            ),
            seconds=float(v.get("seconds", {}).get(lang, 0)),
        )
        for lang in v.get("languages", [])
    ]
    chapters = [ChapterOut(title=c["title"], start=c["start"]) for c in v.get("chapters", [])]
    return VideoOut(summary=await _summary(videos, v), tracks=tracks, chapters=chapters)


@router.put("/finished/{item}", response_model=FinishedOut)
async def mark_finished(item: str, s: Read, maker: Maker, videos: Videos) -> Any:
    """Marks a lesson (its id) or an explainer (``video:<id>``) as finished for this
    person. Doing it again changes nothing."""
    progress.check_item(item, set(_explainers(await videos.manifest())))
    async with tenant_session(s.ctx, maker) as session:
        at = await progress.mark(session, s.ctx, item)
    return FinishedOut(item=item, finished_at=at)


@router.delete("/finished/{item}", status_code=204)
async def unmark_finished(item: str, s: Read, maker: Maker, videos: Videos) -> Response:
    progress.check_item(item, set(_explainers(await videos.manifest())))
    async with tenant_session(s.ctx, maker) as session:
        await progress.unmark(session, s.ctx, item)
    return Response(status_code=204)
