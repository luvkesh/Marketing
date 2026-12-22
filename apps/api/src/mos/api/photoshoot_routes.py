"""Studio pictures from the owner's own photo (backlog S.2, ``mos.creative.photoshoots``)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.creative_routes import AssetOut, AssetVersionOut, Tag, _one
from mos.api.deps import BrandScope, Maker, Media, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.core.db import tenant_session
from mos.creative import assets, photoshoots
from mos.creative.models import MAX_TAGS
from mos.model_gateway.media import MAX_SEED

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["assets"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
LookKey = Literal[
    "white", "soft_grey", "warm", "colour", "marble", "wood", "outdoors", "festive", "pastel"
]
assert set(photoshoots.LOOKS) == set(LookKey.__args__)  # type: ignore[attr-defined]  # noqa: S101
# Two fewer than an asset takes: a picture carries its own two tags.
MAX_OWN_TAGS = MAX_TAGS - 2


class PhotoLookOut(BaseModel):
    key: LookKey
    label: str
    kind: Literal["plain", "scene"] = Field(
        description="plain: a backdrop drawn in code; scene: a background painted by the model."
    )
    needs_colour: bool
    cost_nanos: int | None = Field(
        description="What one picture in this look costs; none where it is not turned on."
    )


class PhotoLooksOut(BaseModel):
    available: bool = Field(description="Whether studio pictures are turned on here.")
    currency: str | None
    cutout_cost_nanos: int | None = Field(
        description="What cutting the product out of a new photo costs, once per photo."
    )
    shapes: list[photoshoots.Shape]
    looks: list[PhotoLookOut]
    video_cost_nanos: int | None = Field(
        description="What a short upright video from a picture costs, charged once it is "
        "made; null where video is not turned on."
    )
    video_seconds: int
    video_second_nanos: dict[str, int] = Field(
        description="What a second of video costs at each size (540p, 720p), charged once "
        "it is made; empty where video is not turned on."
    )


class PhotoShootIn(BaseModel):
    """One studio picture of the photo ``source_version_id`` in a look. The same request
    returns the picture already made, at no cost; give another seed for another take of a
    scene look."""

    model_config = ConfigDict(extra="forbid")
    source_version_id: UUID
    look: LookKey
    shape: photoshoots.Shape = "1:1"
    colour: str | None = Field(
        default=None,
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="The backdrop of the colour look, as #rrggbb.",
    )
    seed: int = Field(default=0, ge=0, le=MAX_SEED)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_OWN_TAGS)
    max_cost_minor: int | None = Field(
        default=None, gt=0, description="The most each model call may cost, in US cents."
    )


class PhotoShootOut(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    cutout_version_id: UUID = Field(description="The photo's cut-out the picture was made from.")
    reused: bool = Field(description="An earlier picture made from the same request.")
    cost_nanos: int = Field(
        description="What this request cost: the picture, and the cut-out when it was new."
    )
    currency: str


@router.get("/photo-shoots/looks", response_model=PhotoLooksOut)
async def list_looks(s: Read, media: Media) -> PhotoLooksOut:
    """The looks a studio picture can have, with what each costs here."""
    looks: list[PhotoLookOut] = []
    cutout: int | None = None
    for look in photoshoots.LOOKS.values():
        price = photoshoots.price_of(media, look)
        if price is not None:
            cutout = price[1]
        looks.append(
            PhotoLookOut(
                key=look.key,
                label=look.label,
                kind=look.kind,
                needs_colour=look.key == "colour",
                cost_nanos=None if price is None else price[0],
            )
        )
    return PhotoLooksOut(
        available=cutout is not None,
        currency=media.currency if media is not None and cutout is not None else None,
        cutout_cost_nanos=cutout,
        shapes=list(photoshoots.SIZES),
        looks=looks,
        video_cost_nanos=photoshoots.video_price(media),
        video_seconds=photoshoots.VIDEO_SECONDS,
        video_second_nanos=photoshoots.video_second_prices(media),
    )


@router.post("/assets/photo-shoots", response_model=PhotoShootOut, status_code=201)
async def make_studio_picture(
    body: PhotoShootIn,
    s: Write,
    maker: Maker,
    store: Store,
    media: Media,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> PhotoShootOut:
    """Makes a studio picture of the brand's photo (201; the version is ``verifying``
    until its checks finish) or returns the one made from the same request (``reused``).
    The product is cut out once per photo and kept. 503 ``no_photo_editing`` where it is
    not turned on; 422 ``photo_unusable``, ``photo_unlicensed``, ``no_subject``,
    ``unreadable_image``, ``colour_required``, ``colour_not_used``,
    ``generation_rejected``; 429 ``quota_exceeded``; 409 ``over_budget``; 503
    ``generation_unavailable``."""
    limit = None if body.max_cost_minor is None else body.max_cost_minor * 10**7
    # The cut-out is committed on its own: it stays when the picture then fails.
    async with tenant_session(s.ctx, maker) as session:
        cut = await photoshoots.cutout(
            session,
            s.ctx,
            media,
            store,
            s.brand_id,
            body.source_version_id,
            max_bytes=limits.max_bytes,
            max_cost_nanos=limit,
        )
        cut_id = cut.version.id
    if not cut.reused:
        background.add_task(assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, cut_id)
    async with tenant_session(s.ctx, maker) as session:
        made = await photoshoots.picture(
            session,
            s.ctx,
            media,
            store,
            s.brand_id,
            body.source_version_id,
            cut_id,
            look=body.look,
            shape=body.shape,
            colour=body.colour,
            seed=body.seed,
            title=body.title,
            tags=body.tags,
            max_bytes=limits.max_bytes,
            max_cost_nanos=limit,
        )
        out = PhotoShootOut(
            asset=await _one(session, made.asset),
            version=AssetVersionOut.model_validate(made.version),
            cutout_version_id=cut_id,
            reused=made.reused,
            cost_nanos=made.cost_nanos + cut.cost_nanos,
            currency=made.currency,
        )
    if not made.reused:
        background.add_task(
            assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, made.version.id
        )
    return out
