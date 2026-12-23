"""The guide videos' files for the operator (owner, 2026-12-22: "Export the master video in
4K UHD, 16:9. Create additional 9:16 and 1:1 versions for social media."): every lesson and
explainer video with the files made of it, and a short-lived link to download one. The files
are the product's own content, not a business's. Admin sign-in only; reads change nothing."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mos.academy import course
from mos.academy.videos import LANGUAGE_NAMES, Manifest
from mos.api.academy_routes import Videos
from mos.api.deps import CurrentAdmin
from mos.core.errors import not_found

router = APIRouter(prefix="/admin/v1/guide-videos", tags=["platform admin"])

Shape = Literal["app", "uhd", "vertical", "square"]
# The film the app plays, then the files made for downloading (tools/video/FORMAT.md).
SHAPES: tuple[Shape, ...] = ("app", "uhd", "vertical", "square")


class AdminVideoFileOut(BaseModel):
    language: str
    language_name: str
    format: Shape = Field(
        description="app (1080p, the one the Academy plays), uhd (the 4K 16:9 master), "
        "vertical (9:16) or square (1:1)."
    )
    width: int
    height: int
    bytes: int


class AdminVideoOut(BaseModel):
    id: str
    kind: Literal["academy", "explainer"]
    title: str
    # The lesson's place in its course; null for a video outside a course.
    course: str | None
    chapter: int | None
    chapter_title: str | None
    lesson: int | None = Field(description="Counted within the chapter.")
    built_at: datetime | None
    files: list[AdminVideoFileOut] = Field(description="Empty while the video is not made yet.")


class AdminVideosOut(BaseModel):
    videos: list[AdminVideoOut]
    # Why there are no files: not_set_up, unreachable, or null.
    unavailable: str | None


class AdminVideoLinkOut(BaseModel):
    url: str = Field(description="Downloads the file; works for a few hours.")
    file_name: str


def _file(v: dict[str, Any], lang: str, shape: Shape) -> tuple[str, AdminVideoFileOut] | None:
    """The file's key in the bucket and what it is, or None when it was never made."""
    if lang not in v.get("languages", []):
        return None
    name = LANGUAGE_NAMES.get(lang, lang)
    if shape == "app":
        size = int(v.get("bytes", {}).get(lang, 0))
        out = AdminVideoFileOut(
            language=lang, language_name=name, format="app", width=1920, height=1080, bytes=size
        )
        return f"{v['path']}/{lang}.mp4", out
    made = v.get("formats", {}).get(lang, {}).get(shape)
    if not made:
        return None
    # A file keeps its own path: it may be from an earlier build than the app's film.
    return f"{made['path']}/{made['file']}", AdminVideoFileOut(
        language=lang,
        language_name=name,
        format=shape,
        width=int(made["width"]),
        height=int(made["height"]),
        bytes=int(made["bytes"]),
    )


def _files(v: dict[str, Any] | None) -> list[AdminVideoFileOut]:
    if v is None:
        return []
    found = (_file(v, lang, shape) for lang in v.get("languages", []) for shape in SHAPES)
    return [f[1] for f in found if f is not None]


def _listed(manifest: Manifest) -> list[AdminVideoOut]:
    """Every lesson in the order of its course, made or not, then the other videos."""
    rows: list[AdminVideoOut] = []
    for c in course.courses():
        for place in c.places:
            v = manifest.videos.get(place.lesson.video_id)
            rows.append(
                AdminVideoOut(
                    id=place.lesson.video_id,
                    kind="academy",
                    title=place.lesson.title,
                    course=c.title,
                    chapter=place.chapter,
                    chapter_title=place.module.title,
                    lesson=place.module.lessons.index(place.lesson) + 1,
                    built_at=v.get("built_at") if v else None,
                    files=_files(v),
                )
            )
    known = {r.id for r in rows}
    for key, v in sorted(manifest.videos.items()):
        if key in known or v.get("kind") != "explainer":
            continue
        title = v.get("title", {})
        rows.append(
            AdminVideoOut(
                id=key,
                kind="explainer",
                title=title.get("en") or next(iter(title.values()), key),
                course=None,
                chapter=None,
                chapter_title=None,
                lesson=None,
                built_at=v.get("built_at"),
                files=_files(v),
            )
        )
    return rows


@router.get("", response_model=AdminVideosOut)
async def list_guide_videos(admin: CurrentAdmin, videos: Videos) -> AdminVideosOut:
    manifest = await videos.manifest()
    return AdminVideosOut(videos=_listed(manifest), unavailable=manifest.unavailable)


@router.get("/{video_id}/{language}/{shape}", response_model=AdminVideoLinkOut)
async def guide_video_link(
    video_id: str, language: str, shape: Shape, admin: CurrentAdmin, videos: Videos
) -> AdminVideoLinkOut:
    """A link that downloads one file. Only files the manifest lists: the path is never built
    from the address."""
    v = (await videos.manifest()).videos.get(video_id)
    found = _file(v, language, shape) if v else None
    if v is None or found is None:
        raise not_found("video file")
    key, made = found
    name = f"{v['id']}-{language}-{made.width}x{made.height}.mp4"
    url = await videos.link(key, "video/mp4", download_as=name)
    return AdminVideoLinkOut(url=url, file_name=name)
