"""A post from a picture (backlog S.4, ``mos.creative.photo_posts``): one stored picture
becomes a planned post whose caption is written and approved like any content. Starting one
plans a calendar entry and drafts a brief (``planning.write`` and ``creative.write``);
reading needs ``brand.read``; going on with the next step needs ``creative.write``."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import photo_posts

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["creative"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Plan = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Stage = Literal[photo_posts.STAGES]  # type: ignore[valid-type]


class PhotoPostIn(BaseModel):
    asset_version_id: UUID = Field(description="A stored picture of the brand.")
    about: str = Field(
        min_length=1, max_length=photo_posts.MAX_ABOUT, description="What the picture shows."
    )
    say: str | None = Field(
        default=None,
        max_length=photo_posts.MAX_SAY,
        description="What the owner wants said (an offer, an occasion), if anything.",
    )
    channel: str = Field(min_length=1, max_length=30)
    format: str = Field(min_length=1, max_length=30)
    objective_id: UUID
    kpi_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=60,
        description="The KPI the post is judged by. Default: the goal's main KPI.",
    )
    planned_local: datetime | None = Field(
        default=None,
        description="Wall-clock time in the brand's time zone. Default: the next full hour.",
    )


class PhotoPostOut(BaseModel):
    id: UUID
    asset_version_id: UUID
    calendar_entry_id: UUID
    topic: str | None
    channel: str | None
    format: str | None
    started_by: UUID
    started_at: datetime
    stage: Stage
    next_step: str | None = Field(description="What going on does now; null while it waits.")
    waiting: str | None = Field(description="What it waits for, in words.")
    brief_id: UUID | None
    brief_status: str | None
    production_id: UUID | None
    master_content_id: UUID | None
    master_status: str | None
    post_production_id: UUID | None
    adaptation_id: UUID | None
    adaptation_status: str | None
    data_realm: str


def photo_post_out(p: photo_posts.Progress) -> PhotoPostOut:
    def of(row: Any, name: str) -> Any:
        return getattr(row, name) if row is not None else None

    return PhotoPostOut(
        id=p.row.id,
        asset_version_id=p.row.asset_version_id,
        calendar_entry_id=p.row.calendar_entry_id,
        topic=of(p.entry, "topic"),
        channel=of(p.entry, "channel"),
        format=of(p.entry, "format"),
        started_by=p.row.started_by,
        started_at=p.row.created_at,
        stage=p.stage,
        next_step=p.next_step,
        waiting=p.waiting,
        brief_id=of(p.brief, "id"),
        brief_status=of(p.brief, "status"),
        production_id=of(p.production, "id"),
        master_content_id=of(p.master, "id"),
        master_status=of(p.master, "status"),
        post_production_id=of(p.post_production, "id"),
        adaptation_id=of(p.post, "id"),
        adaptation_status=of(p.post, "status"),
        data_realm=p.row.data_realm,
    )


@router.post("/photo-posts", response_model=PhotoPostOut, status_code=201)
async def start_photo_post(body: PhotoPostIn, s: Plan, maker: Maker) -> PhotoPostOut:
    """Plans a post for a stored picture that fits the format and has a usable licence
    (422 ``picture_unfit`` names what does not fit), drafts its brief from what the picture
    shows and sends the brief for review. Nothing is published."""
    async with tenant_session(s.ctx, maker) as session:
        row = await photo_posts.start(
            session,
            s.ctx,
            s.brand_id,
            photo_posts.StartIn(
                asset_version_id=body.asset_version_id,
                about=body.about,
                say=body.say,
                channel=body.channel,
                format=body.format,
                objective_id=body.objective_id,
                kpi_key=body.kpi_key,
                planned_local=body.planned_local,
            ),
        )
        return photo_post_out(await photo_posts.progress(session, row))


@router.get("/photo-posts", response_model=list[PhotoPostOut])
async def list_photo_posts(
    s: Read, maker: Maker, asset_version_id: Annotated[UUID | None, Query()] = None
) -> list[PhotoPostOut]:
    """Newest first, each with its stage; optionally the posts of one picture."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            photo_post_out(await photo_posts.progress(session, row))
            for row in await photo_posts.listed(session, s.brand_id, asset_version_id)
        ]


@router.get("/photo-posts/{photo_post_id}", response_model=PhotoPostOut)
async def get_photo_post(photo_post_id: UUID, s: Read, maker: Maker) -> PhotoPostOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await photo_posts.get(session, s.brand_id, photo_post_id)
        return photo_post_out(await photo_posts.progress(session, row))


@router.post("/photo-posts/{photo_post_id}/proceed", response_model=PhotoPostOut)
async def proceed_photo_post(photo_post_id: UUID, s: Write, maker: Maker) -> PhotoPostOut:
    """Does the next step that needs no decision, as the person asking (409 ``waiting``
    while a person has to decide or a writer is at work)."""
    async with tenant_session(s.ctx, maker) as session:
        row = await photo_posts.get(session, s.brand_id, photo_post_id)
        return photo_post_out(await photo_posts.proceed(session, s.ctx, row))
