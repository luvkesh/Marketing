"""The Academy (``mos.academy``): the courses, chapter by chapter, with each lesson's video and
its place in the course, the explainer videos, and what the signed-in person has finished and
should open next. Reading needs ``brand.read``; a person marks only their own progress."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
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
    # Its place in its course, counted from 1: "lesson 7 of 48".
    position: int
    # Whether it is a class as well as a video (a challenge, a brief for the AI, checks and
    # practice): GET /academy/lessons/{id} carries them.
    has_workbook: bool


class CourseChapterOut(BaseModel):
    id: str
    # Counted from 1 within the course.
    number: int
    title: str
    summary: str
    icon: str
    lessons: list[LessonOut]


class LessonRef(BaseModel):
    """A pointer to a lesson: enough to offer it as the next thing to open."""

    id: str
    title: str
    position: int
    chapter: int
    chapter_title: str
    has_video: bool


class CourseOut(BaseModel):
    id: str
    title: str
    summary: str
    chapters: list[CourseChapterOut]
    finished: int
    total: int
    # Where to continue: the first lesson not finished that can be opened. Null once the
    # course is finished, or while none of what is left can be opened yet.
    next_lesson: LessonRef | None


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
    courses: list[CourseOut]
    levels: list[str]
    tags: list[TagOut]
    paths: list[PathOut]
    guides: list[GuideOut]
    finished: int
    total: int
    # Why no video can be shown yet: not_set_up, unreachable, or null.
    videos_unavailable: str | None


class TallOut(BaseModel):
    """The same film drawn 9:16, for a phone held upright: the same words at the same times,
    so the subtitles and chapters are the track's."""

    video_url: str
    poster_url: str | None


class TrackOut(BaseModel):
    language: str
    name: str
    video_url: str
    captions_url: str
    chapters_url: str
    seconds: float
    # Null for a film that was only made wide.
    tall: TallOut | None


class ChapterOut(BaseModel):
    title: dict[str, str]
    start: dict[str, float]


class VideoOut(BaseModel):
    summary: VideoSummary
    tracks: list[TrackOut]
    chapters: list[ChapterOut]


class WorkbookOut(BaseModel):
    # The language the four texts are in: the one asked for, or "en" when the lesson is
    # not written in it.
    language: str
    challenge: str
    brief: str
    review: list[str]
    practice: str


class CourseRef(BaseModel):
    id: str
    title: str
    finished: int
    total: int
    chapters: int


class ChapterRef(BaseModel):
    id: str
    number: int
    title: str
    icon: str


class LessonPageOut(BaseModel):
    """One lesson as a class: where it sits, its video once made, its workbook, and the
    lessons before and after it."""

    lesson: LessonOut
    course: CourseRef
    chapter: ChapterRef
    workbook: WorkbookOut | None
    video: VideoOut | None
    previous: LessonRef | None
    next: LessonRef | None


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
        # Null when the poster is not in the bucket: the page then shows the chapter's art
        # instead of a broken image.
        poster_url=await videos.link(f"{v['path']}/poster.jpg", "image/jpeg")
        if v.get("has_poster", True)
        else None,
    )


def _explainers(manifest: Manifest) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in manifest.videos.items() if v.get("kind") == "explainer"}


def _filmed(manifest: Manifest) -> frozenset[str]:
    """The ids of the lessons whose video has been made (in a manifest from
    ``GuideVideos.usable``: its film is really in the bucket)."""
    return frozenset(
        lesson.id
        for m in course.modules()
        for lesson in m.lessons
        if lesson.video_id in manifest.videos
    )


async def _lesson(
    videos: GuideVideos, manifest: Manifest, place: course.Place, done: dict[str, datetime]
) -> LessonOut:
    lesson = place.lesson
    v = manifest.videos.get(lesson.video_id)
    return LessonOut(
        id=lesson.id,
        title=lesson.title,
        summary=lesson.summary,
        try_segment=lesson.try_segment,
        level=lesson.level,
        tags=list(lesson.tags),
        video=await _summary(videos, v) if v else None,
        finished_at=done.get(lesson.id),
        position=place.position,
        has_workbook=lesson.workbook is not None,
    )


def _ref(place: course.Place | None, filmed: frozenset[str]) -> LessonRef | None:
    if place is None:
        return None
    return LessonRef(
        id=place.lesson.id,
        title=place.lesson.title,
        position=place.position,
        chapter=place.chapter,
        chapter_title=place.module.title,
        has_video=place.lesson.id in filmed,
    )


async def _tall(videos: GuideVideos, v: dict[str, Any], lang: str) -> TallOut | None:
    if lang not in v.get("tall", []):
        return None
    return TallOut(
        video_url=await videos.link(f"{v['path']}/{lang}.tall.mp4", "video/mp4"),
        poster_url=await videos.link(f"{v['path']}/poster.tall.jpg", "image/jpeg")
        if v.get("has_tall_poster")
        else None,
    )


async def _video(videos: GuideVideos, v: dict[str, Any]) -> VideoOut:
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
            tall=await _tall(videos, v, lang),
        )
        for lang in v.get("languages", [])
    ]
    chapters = [ChapterOut(title=c["title"], start=c["start"]) for c in v.get("chapters", [])]
    return VideoOut(summary=await _summary(videos, v), tracks=tracks, chapters=chapters)


@router.get("", response_model=AcademyOut)
async def get_academy(s: Read, maker: Maker, videos: Videos) -> Any:
    """Every course with its chapters and lessons in order, each lesson with its place in
    the course and its video when it has been made; per course, how much this person has
    finished and the lesson to continue with; and the explainer videos."""
    manifest = await videos.usable(await videos.manifest())
    async with tenant_session(s.ctx, maker) as session:
        done = await progress.finished(session, s.ctx)
    filmed = _filmed(manifest)
    courses = []
    for c in course.courses():
        chapters: dict[str, CourseChapterOut] = {}
        for place in c.places:
            m = place.module
            chapter = chapters.setdefault(
                m.id,
                CourseChapterOut(
                    id=m.id,
                    number=place.chapter,
                    title=m.title,
                    summary=m.summary,
                    icon=m.icon,
                    lessons=[],
                ),
            )
            chapter.lessons.append(await _lesson(videos, manifest, place, done))
        courses.append(
            CourseOut(
                id=c.id,
                title=c.title,
                summary=c.summary,
                chapters=list(chapters.values()),
                finished=len(c.lesson_ids & set(done)),
                total=len(c.places),
                next_lesson=_ref(course.next_unfinished(c, set(done), filmed), filmed),
            )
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
    outline = course.outline()
    return AcademyOut(
        courses=courses,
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


@router.get("/lessons/{lesson_id}", response_model=LessonPageOut)
async def get_lesson(
    lesson_id: str,
    s: Read,
    maker: Maker,
    videos: Videos,
    lang: Annotated[
        str | None,
        Query(
            max_length=16,
            description="The language to read the workbook in, such as hi or hi-IN. "
            "English when the lesson is not written in it.",
        ),
    ] = None,
) -> Any:
    """One lesson as a class: its place in the course ("lesson 7 of 48, chapter 4"), its
    video with short-lived links once it has been made (null until then), its workbook in
    the language asked for, and the lessons before and after it that can be opened."""
    found = course.find(lesson_id)
    if found is None:
        raise not_found("academy lesson")
    c, place = found
    manifest = await videos.usable(await videos.manifest())
    filmed = _filmed(manifest)
    # A lesson with nothing to open yet (no video, no workbook) has no page: the Academy shows
    # it as "coming soon", and it cannot be finished.
    if not course.can_open(place.lesson, filmed):
        raise not_found("academy lesson")
    async with tenant_session(s.ctx, maker) as session:
        done = await progress.finished(session, s.ctx)
    before, after = course.neighbours(c, place, filmed)
    book = place.lesson.workbook.said(lang) if place.lesson.workbook else None
    v = manifest.videos.get(place.lesson.video_id)
    return LessonPageOut(
        lesson=await _lesson(videos, manifest, place, done),
        course=CourseRef(
            id=c.id,
            title=c.title,
            finished=len(c.lesson_ids & set(done)),
            total=len(c.places),
            chapters=len(c.modules),
        ),
        chapter=ChapterRef(
            id=place.module.id,
            number=place.chapter,
            title=place.module.title,
            icon=place.module.icon,
        ),
        workbook=WorkbookOut(
            language=book.language,
            challenge=book.challenge,
            brief=book.brief,
            review=list(book.review),
            practice=book.practice,
        )
        if book
        else None,
        video=await _video(videos, v) if v else None,
        previous=_ref(before, filmed),
        next=_ref(after, filmed),
    )


@router.get("/videos/{video_id}", response_model=VideoOut)
async def get_video(video_id: str, s: Read, videos: Videos) -> Any:
    """One video with a short-lived link per language to the film, its subtitles and its
    chapter marks. 404 until the video has been made."""
    _ = s
    v = (await videos.usable(await videos.manifest())).videos.get(video_id)
    if v is None:
        raise not_found("video")
    return await _video(videos, v)


@router.put("/finished/{item}", response_model=FinishedOut)
async def mark_finished(item: str, s: Read, maker: Maker, videos: Videos) -> Any:
    """Marks a lesson (its id) or an explainer (``video:<id>``) as finished for this
    person. Doing it again changes nothing."""
    manifest = await videos.usable(await videos.manifest())
    progress.check_item(item, set(_explainers(manifest)), _filmed(manifest))
    async with tenant_session(s.ctx, maker) as session:
        at = await progress.mark(session, s.ctx, item)
    return FinishedOut(item=item, finished_at=at)


@router.delete("/finished/{item}", status_code=204)
async def unmark_finished(item: str, s: Read, maker: Maker, videos: Videos) -> Response:
    # Unmarking takes any lesson of the course, so a mark made before can always be undone.
    progress.check_item(item, set(_explainers(await videos.manifest())))
    async with tenant_session(s.ctx, maker) as session:
        await progress.unmark(session, s.ctx, item)
    return Response(status_code=204)
