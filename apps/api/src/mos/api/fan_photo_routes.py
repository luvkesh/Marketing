"""Fan Photos: customers' own posts about the brand, reused only after the owner says yes.
Reading needs ``brand.read``; every step needs ``creative.write`` and a person (an agent or
the system cannot record an answer). Nothing here sends anything: a person sends the ask
from their own account and records what the owner said."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.community import fan_photos
from mos.community.fan_photo_models import (
    EVENT_KINDS,
    FOUND_BY,
    MAX_CAPTION,
    MAX_HANDLE,
    MAX_REQUEST,
    MAX_URL,
    MAX_WORDS,
    PLATFORMS,
    SCOPES,
    STATUSES,
    VIA,
    FanPhoto,
    FanPhotoEvent,
)
from mos.core.db import tenant_session
from mos.creative import assets
from mos.creative.models import AssetVersion

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["fan photos"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Status = Literal[STATUSES]  # type: ignore[valid-type]
Scope = Literal[SCOPES]  # type: ignore[valid-type]
Via = Literal[VIA]  # type: ignore[valid-type]


class FanPhotoEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: Literal[EVENT_KINDS]  # type: ignore[valid-type]
    words: str | None = Field(description="The ask as sent, or the owner's own words.")
    via: Via | None
    proof_url: str | None
    asset_id: UUID | None
    by_user: UUID | None
    at: datetime


class FanPhotoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    platform: Literal[PLATFORMS]  # type: ignore[valid-type]
    post_url: str
    author_handle: str
    caption: str | None
    media_url: str | None
    found_by: Literal[FOUND_BY]  # type: ignore[valid-type]
    status: Status
    agree_tag: str = Field(description="The words the owner replies with to say yes.")
    scope: Scope
    request: str | None = Field(description="The ask as sent: what a yes agrees to.")
    asset_id: UUID | None = Field(description="The photo in Files, kept after the yes.")
    photo_version_id: UUID | None = Field(
        description="The file's newest stored version, to show the photo; none without a file."
    )
    photo_type: str | None = Field(description="That version's type, such as image/jpeg.")
    data_realm: str
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime
    history: list[FanPhotoEventOut] = Field(description="Every step, oldest first.")


class FanPhotoUseOut(BaseModel):
    publication_id: UUID
    adaptation_id: UUID = Field(description="Its post page, where it can be taken down.")
    channel: str
    status: str
    url: str | None
    scheduled_at: datetime


class FanPhotoDetailOut(FanPhotoOut):
    uses: list[FanPhotoUseOut] = Field(
        description="Posts that show the photo: scheduled, waiting or live."
    )


class FanPhotoCountsOut(BaseModel):
    counts: dict[str, int] = Field(description="Fan photos in each state, zero included.")


class FanPhotoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_url: str = Field(min_length=9, max_length=MAX_URL, description="The post's link.")
    author_handle: str = Field(min_length=1, max_length=MAX_HANDLE + 1)
    caption: str | None = Field(None, max_length=MAX_CAPTION)
    scope: Scope = "posts"
    realm: Literal["live", "demo"] = "live"


class AskOut(BaseModel):
    text: str


class AskedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(min_length=1, max_length=MAX_REQUEST, description="As you sent it.")
    via: Via
    scope: Scope


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    yes: bool
    words: str | None = Field(None, max_length=MAX_WORDS, description="Their own words.")
    via: Via
    proof_url: str | None = Field(None, max_length=MAX_URL)
    from_owner: bool = Field(False, description="The answer came from who posted it.")


class PhotoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: UUID


class WithdrawnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: str | None = Field(None, max_length=MAX_WORDS)
    via: Via
    proof_url: str | None = Field(None, max_length=MAX_URL)


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    back: bool = Field(False, description="Put a dismissed one back to found.")


def _out(
    row: FanPhoto, events: list[FanPhotoEvent], photo: AssetVersion | None = None
) -> FanPhotoOut:
    return FanPhotoOut.model_validate(
        {
            **{c.key: getattr(row, c.key) for c in FanPhoto.__table__.columns},
            "photo_version_id": photo.id if photo else None,
            "photo_type": photo.detected_type if photo else None,
            "history": [FanPhotoEventOut.model_validate(e) for e in events],
        }
    )


async def _photos(session: Any, rows: list[FanPhoto]) -> dict[UUID, AssetVersion]:
    return await assets.current_versions(session, [r.asset_id for r in rows if r.asset_id])


async def _detail(session: Any, row: FanPhoto) -> FanPhotoDetailOut:
    events = await fan_photos.history(session, row.id)
    photo = (await _photos(session, [row])).get(row.asset_id) if row.asset_id else None
    used = await fan_photos.uses(session, row.brand_id, row.asset_id)
    return FanPhotoDetailOut(
        **_out(row, events, photo).model_dump(),
        uses=[FanPhotoUseOut(**vars(u)) for u in used],
    )


@router.get("/brands/{brand_id}/fan-photos", response_model=list[FanPhotoOut])
async def list_fan_photos(
    s: Read,
    maker: Maker,
    status: Annotated[Status | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    """Newest first, each with its record."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await fan_photos.listed(
            session, s.brand_id, status=status, limit=limit, offset=offset
        )
        events = await fan_photos.histories(session, [r.id for r in rows])
        photos = await _photos(session, rows)
        return [_out(r, events[r.id], photos.get(r.asset_id) if r.asset_id else None) for r in rows]


@router.get("/brands/{brand_id}/fan-photos/counts", response_model=FanPhotoCountsOut)
async def count_fan_photos(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return FanPhotoCountsOut(counts=await fan_photos.counted(session, s.brand_id))


@router.post("/brands/{brand_id}/fan-photos", response_model=FanPhotoDetailOut, status_code=201)
async def add_fan_photo(body: FanPhotoIn, s: Write, maker: Maker) -> Any:
    """Add a customer's post by its link. 409 ``already_added`` names the one on the list."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.add(
            session,
            s.ctx,
            s.brand_id,
            post_url=body.post_url,
            author_handle=body.author_handle,
            caption=body.caption,
            scope=body.scope,
            realm=body.realm,
        )
        return await _detail(session, row)


@router.get("/brands/{brand_id}/fan-photos/{fan_photo_id}", response_model=FanPhotoDetailOut)
async def get_fan_photo(fan_photo_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await _detail(session, await fan_photos.get(session, s.brand_id, fan_photo_id))


@router.get("/brands/{brand_id}/fan-photos/{fan_photo_id}/ask", response_model=AskOut)
async def draft_fan_photo_ask(
    fan_photo_id: UUID, s: Read, maker: Maker, scope: Annotated[Scope | None, Query()] = None
) -> Any:
    """The ask, written in code, for a person to edit and send from their own account."""
    async with tenant_session(s.ctx, maker) as session:
        text = await fan_photos.suggested_ask(session, s.brand_id, fan_photo_id, scope)
        return AskOut(text=text)


@router.post("/brands/{brand_id}/fan-photos/{fan_photo_id}/asked", response_model=FanPhotoDetailOut)
async def fan_photo_asked(fan_photo_id: UUID, body: AskedIn, s: Write, maker: Maker) -> Any:
    """You sent the ask yourself: the words are kept, and must hold the yes words."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.asked(
            session,
            s.ctx,
            s.brand_id,
            fan_photo_id,
            request=body.request,
            via=body.via,
            scope=body.scope,
        )
        return await _detail(session, row)


@router.post(
    "/brands/{brand_id}/fan-photos/{fan_photo_id}/answer", response_model=FanPhotoDetailOut
)
async def fan_photo_answer(fan_photo_id: UUID, body: AnswerIn, s: Write, maker: Maker) -> Any:
    """Record the owner's answer in their own words. A yes needs their words and must come
    from who posted it; a yes in a comment must hold the yes words."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.answered(
            session,
            s.ctx,
            s.brand_id,
            fan_photo_id,
            yes=body.yes,
            words=body.words,
            via=body.via,
            proof_url=body.proof_url,
            from_owner=body.from_owner,
        )
        return await _detail(session, row)


@router.post("/brands/{brand_id}/fan-photos/{fan_photo_id}/photo", response_model=FanPhotoDetailOut)
async def keep_fan_photo(fan_photo_id: UUID, body: PhotoIn, s: Write, maker: Maker) -> Any:
    """After a yes: the file in Files that holds the photo. Its licence is recorded."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.keep_photo(session, s.ctx, s.brand_id, fan_photo_id, body.asset_id)
        return await _detail(session, row)


@router.post(
    "/brands/{brand_id}/fan-photos/{fan_photo_id}/withdrawn", response_model=FanPhotoDetailOut
)
async def fan_photo_withdrawn(fan_photo_id: UUID, body: WithdrawnIn, s: Write, maker: Maker) -> Any:
    """The owner changed their mind: the licence ends and the file is archived, so no new
    post can show it. ``uses`` lists the posts to take down."""
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.withdrawn(
            session,
            s.ctx,
            s.brand_id,
            fan_photo_id,
            words=body.words,
            via=body.via,
            proof_url=body.proof_url,
        )
        return await _detail(session, row)


@router.post(
    "/brands/{brand_id}/fan-photos/{fan_photo_id}/dismiss", response_model=FanPhotoDetailOut
)
async def dismiss_fan_photo(fan_photo_id: UUID, body: DismissIn, s: Write, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await fan_photos.dismissed(session, s.ctx, s.brand_id, fan_photo_id, back=body.back)
        return await _detail(session, row)
