"""Clip Mine (owner 2026-12-28): long videos the business uploads, and the short vertical
clips cut from them (``mos.creative.clip_mine``)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.creative_routes import UploadTicket
from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.creative import clip_mine
from mos.creative import clip_moments as moments
from mos.creative.clip_mine_models import ClipSource, MinedClip
from mos.creative.models import AssetVersion
from mos.model_gateway import transcription
from mos.plans import price_list
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["clip mine"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Length = Literal["short", "medium", "long"]
Frame = Literal["fill", "fit"]
PLAY_SECONDS = 3600


class ClipLengthOut(BaseModel):
    id: Length
    label: str
    min_seconds: float
    max_seconds: float


class ClipOptionsOut(BaseModel):
    rights_text: str
    lengths: list[ClipLengthOut]
    languages: list[str]
    default_count: int
    max_count: int
    max_bytes: int
    max_seconds: int
    min_seconds: int
    credits_per_minute: int = Field(description="Credits for each started minute of the video.")
    credits_per_clip: int
    ai_finder: bool = Field(description="Whether the AI picks the moments (else the rules do).")


LENGTH_LABELS = {"short": "Short", "medium": "Medium", "long": "Long"}


@router.get("/clip-mine/options", response_model=ClipOptionsOut)
async def options(s: Read) -> ClipOptionsOut:
    del s
    prices = price_list.load().actions
    return ClipOptionsOut(
        rights_text=clip_mine.RIGHTS_TEXT,
        lengths=[
            ClipLengthOut(id=k, label=LENGTH_LABELS[k], min_seconds=lo, max_seconds=hi)
            for k, (lo, hi) in moments.LENGTHS.items()
        ],
        languages=["auto", *transcription.LANGUAGES],
        default_count=moments.DEFAULT_CLIPS,
        max_count=moments.MAX_CLIPS,
        max_bytes=clip_mine.MAX_SOURCE_BYTES,
        max_seconds=clip_mine.MAX_SOURCE_SECONDS,
        min_seconds=clip_mine.MIN_SOURCE_SECONDS,
        credits_per_minute=prices[clip_mine.FIND_ACTION],
        credits_per_clip=prices[clip_mine.CUT_ACTION],
        ai_finder=clip_mine.finder_active(),
    )


class ClipSourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    rights: bool = Field(description="The person's tick on ``rights_text``.")
    language: str = Field(default="auto", max_length=10)
    clip_length: Length = "medium"
    clip_count: int = Field(default=moments.DEFAULT_CLIPS, ge=1, le=moments.MAX_CLIPS)
    frame: Frame = "fill"
    captions: bool = True


class ClipSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    status: str
    filename: str
    size_bytes: int
    duration_ms: int | None
    width: int | None
    height: int | None
    language: str
    heard_language: str | None
    clip_length: str
    clip_count: int
    frame: str
    captions: bool
    picked_by: str | None
    error_kind: str | None
    error_detail: str | None
    problem: str | None = Field(default=None, description="Why it stopped, in words.")
    rights_text: str
    rights_at: datetime
    created_at: datetime
    finished_at: datetime | None
    clips_ready: int = 0
    cover_url: str | None = Field(
        default=None, description="A link to watch the best ready clip (1 h), as the cover."
    )
    hooks: list[str] = Field(default_factory=list, description="Ready clips' opening lines.")


class ClipSourceStarted(BaseModel):
    source: ClipSourceOut
    upload: UploadTicket


class MinedClipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    position: int
    status: str
    start_ms: int
    end_ms: int
    hook: str
    title: str
    why: str
    score: int
    focus: int
    frame: str | None
    asset_id: UUID | None
    asset_version_id: UUID | None
    error_kind: str | None
    said: str = Field(default="", description="The words said in the clip.")
    play_url: str | None = Field(default=None, description="A link to watch the clip (1 h).")


class ClipSourceDetailOut(ClipSourceOut):
    clips: list[MinedClipOut]


def _out(row: ClipSource, ready: int = 0) -> ClipSourceOut:
    out = ClipSourceOut.model_validate(row)
    return out.model_copy(update={"problem": clip_mine.say(row.error_kind), "clips_ready": ready})


async def _play_url(session: AsyncSession, store: Store, clip: MinedClip) -> str | None:
    if clip.asset_version_id is None:
        return None
    version = await session.get(AssetVersion, clip.asset_version_id)
    if version is None or version.status != "stored" or not version.detected_type:
        return None
    return await store.presign_download(
        version.storage_key, version.filename, version.detected_type, PLAY_SECONDS
    )


@router.get("/clip-sources", response_model=list[ClipSourceOut])
async def list_sources(s: Read, maker: Maker, store: Store) -> list[ClipSourceOut]:
    async with tenant_session(s.ctx, maker) as session:
        rows = await clip_mine.list_sources(session, s.brand_id)
        out = []
        for row in rows:
            ready = [c for c in await clip_mine.clips(session, row.id) if c.status == "ready"]
            cover = await _play_url(session, store, ready[0]) if ready else None
            shown = _out(row, len(ready))
            out.append(
                shown.model_copy(update={"cover_url": cover, "hooks": [c.hook for c in ready][:3]})
            )
        return out


@router.post("/clip-sources", response_model=ClipSourceStarted, status_code=201)
async def start_source(
    body: ClipSourceIn, s: Write, maker: Maker, store: Store
) -> ClipSourceStarted:
    """A long video and an upload ticket for it: POST the file to ``url`` with ``fields``,
    then call ``.../uploaded``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        made = await clip_mine.start_upload(session, s.ctx, store, s.brand_id, **body.model_dump())
        await session.refresh(made.source)
        up = made.upload
        return ClipSourceStarted(
            source=_out(made.source),
            upload=UploadTicket(url=up.url, fields=up.fields, expires_at=up.expires_at),
        )


async def _detail(session: AsyncSession, store: Store, row: ClipSource) -> ClipSourceDetailOut:
    every = await clip_mine.clips(session, row.id)
    words = moments.expand(row.words)
    shown: list[MinedClipOut] = []
    for c in every:
        out = MinedClipOut.model_validate(c)
        said = " ".join(
            w.text for w in moments.words_between(words, c.start_ms / 1000, c.end_ms / 1000)
        )
        url = await _play_url(session, store, c)
        shown.append(out.model_copy(update={"said": said[:4_000], "play_url": url}))
    ready = sum(1 for c in every if c.status == "ready")
    return ClipSourceDetailOut(**_out(row, ready).model_dump(), clips=shown)


@router.get("/clip-sources/{source_id}", response_model=ClipSourceDetailOut)
async def get_source(source_id: UUID, s: Read, maker: Maker, store: Store) -> ClipSourceDetailOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await clip_mine.get_source(session, s.brand_id, source_id)
        return await _detail(session, store, row)


@router.post("/clip-sources/{source_id}/uploaded", response_model=ClipSourceOut)
async def source_uploaded(source_id: UUID, s: Write, maker: Maker, store: Store) -> ClipSourceOut:
    """The file is sent: checking, hearing, finding and cutting start."""
    async with tenant_session(s.ctx, maker) as session:
        row = await clip_mine.uploaded(session, s.ctx, store, s.brand_id, source_id)
        return _out(row)


@router.post("/clip-sources/{source_id}/retry", response_model=ClipSourceOut)
async def retry_source(source_id: UUID, s: Write, maker: Maker) -> ClipSourceOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await clip_mine.again(session, s.ctx, s.brand_id, source_id)
        return _out(row)


class MinedClipIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hook: str | None = Field(default=None, min_length=1, max_length=100)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, gt=0)
    focus: int | None = Field(default=None, ge=0, le=100)
    frame: Frame | None = None
    drop: bool | None = None


@router.patch("/clips/{clip_id}", response_model=MinedClipOut)
async def change_clip(clip_id: UUID, body: MinedClipIn, s: Write, maker: Maker) -> MinedClip:
    """Change a clip's opening line, times or frame (it is cut again), its name, or drop it."""
    async with tenant_session(s.ctx, maker) as session:
        clip = await clip_mine.change_clip(
            session, s.ctx, s.brand_id, clip_id, **body.model_dump(exclude_unset=True)
        )
        await session.refresh(clip)
        return clip
