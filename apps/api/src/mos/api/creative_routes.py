"""The asset library (backlog 4.3.1): upload, verify, license, list and download a brand's
assets."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, Media, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.brand import style
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.creative import assets, brand_card, brand_logo, generations, licences, renders, templates
from mos.creative.inspect import IMAGE_TYPES
from mos.creative.models import MAX_TAGS, AssetLicense, AssetVersion, CreativeAsset
from mos.model_gateway.media import ASPECT_RATIOS, MAX_PROMPT, MAX_SEED, ImageRequest
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["assets"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]

ImageType = Literal["image/png", "image/jpeg", "image/webp"]
# A video is uploaded as an MP4 (kind "video"); a picture or a logo as an image.
UploadType = Literal["image/png", "image/jpeg", "image/webp", "video/mp4"]
assert set(IMAGE_TYPES) == {"image/png", "image/jpeg", "image/webp"}  # noqa: S101
Tag = Annotated[str, Field(min_length=1, max_length=50)]


# A title of only spaces would leave the file with no name.
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class AssetUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    kind: Literal["image", "logo", "video"] = "image"
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    filename: str = Field(min_length=1, max_length=255)
    content_type: UploadType = Field(description="An MP4 for a video, else PNG, JPEG or WebP.")
    size_bytes: int = Field(gt=0)


class AssetVersionUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    content_type: UploadType
    size_bytes: int = Field(gt=0)


class AssetVersionOut(BaseModel):
    """A version's bytes and checks. ``status`` ``duplicate`` names the kept version with
    the same bytes in ``duplicate_of_id``; ``similar_to`` lists kept versions of the brand
    whose images look almost the same."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_id: UUID
    version: int
    origin: Literal["uploaded", "generated", "rendered", "stock"]
    status: Literal[
        "awaiting_upload", "verifying", "stored", "duplicate", "rejected", "quarantined", "failed"
    ]
    status_reason: str | None
    filename: str
    declared_type: str
    detected_type: str | None
    size_bytes: int
    sha256: str | None
    phash: str | None
    width: int | None
    height: int | None
    duration_ms: int | None
    duplicate_of_id: UUID | None
    similar_to: list[UUID]
    generation: dict[str, Any] | None
    cost_nanos: int | None
    scan_status: str
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    verified_at: datetime | None


LicenceBasis = Literal["owned", "licensed", "generated", "public_domain"]
LicenceStateOut = Literal["valid", "expiring", "expired", "not_started", "missing"]


class AssetLicenceIn(BaseModel):
    """``licensed`` needs ``licensor`` and ``terms``; ``generated`` names the provider in
    ``licensor``."""

    model_config = ConfigDict(extra="forbid")
    basis: LicenceBasis
    licensor: str | None = Field(default=None, max_length=200)
    terms: str | None = Field(default=None, max_length=4000)
    scope: str | None = Field(
        default=None, max_length=1000, description="Where and how the asset may be used."
    )
    source_url: str | None = Field(default=None, max_length=2000, pattern=r"^https?://\S+$")
    reference: str | None = Field(
        default=None, max_length=200, description="The licence's number or order reference."
    )
    starts_on: date | None = None
    expires_on: date | None = Field(default=None, description="The licence's last day.")


class AssetLicenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_id: UUID
    basis: LicenceBasis
    licensor: str | None
    terms: str | None
    scope: str | None
    source_url: str | None
    reference: str | None
    starts_on: date | None
    expires_on: date | None
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime


class AssetOut(BaseModel):
    id: UUID
    kind: Literal["image", "logo", "video", "template", "audio"]
    title: str
    tags: list[str]
    status: Literal["active", "archived"]
    data_realm: Literal["live", "demo"]
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    current_version: AssetVersionOut | None = Field(
        description="The newest stored version; none until one passes its checks."
    )
    licence: AssetLicenceOut | None = Field(description="The newest licence recorded.")
    licence_state: LicenceStateOut = Field(
        description=f"Today, in the brand's time zone; expiring = ends within "
        f"{licences.EXPIRING_DAYS} days."
    )


class AssetDetailOut(AssetOut):
    versions: list[AssetVersionOut] = Field(description="Newest first.")


class UploadTicket(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class AssetUploadStarted(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    upload: UploadTicket


class AssetVersionUploadStarted(BaseModel):
    version: AssetVersionOut
    upload: UploadTicket


class AssetStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "archived"]


class DownloadOut(BaseModel):
    url: str


AspectRatio = Literal["1:1", "4:5", "5:4", "2:3", "3:2", "9:16", "16:9", "21:9", "9:21"]
assert set(AspectRatio.__args__) == set(ASPECT_RATIOS)  # type: ignore[attr-defined]  # noqa: S101


class ImageGenerationIn(BaseModel):
    """A new version of the image asset ``asset_id``, or the first of a new asset named
    ``title``. The same request (prompts, ratio, seed, format) on the same model returns
    the version already made, at no cost; give another seed for another take."""

    model_config = ConfigDict(extra="forbid")
    asset_id: UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT)
    negative_prompt: str | None = Field(default=None, max_length=MAX_PROMPT)
    aspect_ratio: AspectRatio = "1:1"
    seed: int = Field(default=0, ge=0, le=MAX_SEED)
    output_format: Literal["png", "jpeg"] = "png"
    max_cost_minor: int | None = Field(
        default=None, gt=0, description="The most this image may cost, in US cents."
    )
    # Optional so callers need not send it: left out or null means yes.
    brand_look: bool | None = Field(
        default=None,
        description=(
            "Add the brand's look (its style and main customers, GET /style) to the prompt "
            "and what its position never shows to the negative prompt."
        ),
    )
    model: str | None = Field(
        default=None,
        max_length=40,
        description="A picture choice from GET /media-models (it sets what the picture costs); "
        "left out, every model in the usual order at the usual price.",
    )
    reference_version_ids: list[UUID] = Field(
        default_factory=list,
        max_length=6,
        description="The brand's stored pictures to show as they are in the new one (a "
        "product, a place); only models that take pictures are tried.",
    )


class ImageGenerationOut(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    reused: bool = Field(description="An earlier version made from the same request.")
    cost_nanos: int = Field(description="What this request cost (0 when reused).")
    currency: str


def _asset_out(
    asset: CreativeAsset, current: AssetVersion | None, licence: AssetLicense | None, on: date
) -> AssetOut:
    return AssetOut(
        id=asset.id,
        kind=asset.kind,
        title=asset.title,
        tags=list(asset.tags),
        status=asset.status,
        data_realm=asset.data_realm,
        created_by_type=asset.created_by_type,
        created_by_id=asset.created_by_id,
        created_at=asset.created_at,
        current_version=AssetVersionOut.model_validate(current) if current else None,
        licence=AssetLicenceOut.model_validate(licence) if licence else None,
        licence_state=licences.state(licence, on),
    )


class TemplateIn(BaseModel):
    """The next version of the template ``asset_id``, or the first of a new template named
    ``title``. The layout the brand already keeps returns that version."""

    model_config = ConfigDict(extra="forbid")
    asset_id: UUID | None = None
    title: str | None = Field(default=None, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    layout: templates.Layout


class TemplateOut(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    reused: bool = Field(description="The brand already kept this layout.")


class RenderIn(BaseModel):
    """Fills a template version's slots: texts by text slot, the brand's stored image and
    logo versions by image and logo slot. The same inputs return the render already made."""

    model_config = ConfigDict(extra="forbid")
    template_version_id: UUID
    title: str = Field(min_length=1, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    texts: dict[str, Annotated[str, Field(max_length=templates.MAX_TEXT)]] = Field(
        default_factory=dict, max_length=templates.MAX_SLOTS
    )
    images: dict[str, UUID] = Field(default_factory=dict, max_length=templates.MAX_SLOTS)
    output_format: templates.OutputFormat = Field(
        default="png", description="JPEG for channels that take only JPEG (Instagram)."
    )


class RenderFindingOut(BaseModel):
    slot: str
    rule: str


class RenderOut(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    reused: bool = Field(description="An earlier render of the same inputs.")
    findings: list[RenderFindingOut] = Field(
        description="Text whose contrast with what is behind it is too low; QA reads these."
    )


async def _one(session: AsyncSession, asset: CreativeAsset) -> AssetOut:
    current = await assets.current_versions(session, [asset.id])
    licence = await licences.current(session, [asset.id])
    on = await licences.today(session, asset.brand_id)
    return _asset_out(asset, current.get(asset.id), licence.get(asset.id), on)


@router.get("/assets", response_model=list[AssetOut])
async def list_assets(
    s: Read,
    maker: Maker,
    status: Literal["active", "archived"] = "active",
    kind: Literal["image", "logo", "video", "template", "audio"] | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    tag: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    licence: LicenceStateOut | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[AssetOut]:
    """Newest first; ``q`` matches the title or a tag; ``licence`` keeps assets whose
    licence is in that state today. ``offset`` skips that many (the next page); GET
    /assets/count says how many there are in all."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await assets.list_assets(
            session,
            s.brand_id,
            status=status,
            kind=kind,
            q=q,
            tag=tag,
            licence=licence,
            limit=limit,
            offset=offset,
        )
        ids = [a.id for a in rows]
        current = await assets.current_versions(session, ids)
        current_licences = await licences.current(session, ids)
        on = await licences.today(session, s.brand_id)
        return [_asset_out(a, current.get(a.id), current_licences.get(a.id), on) for a in rows]


class AssetCountOut(BaseModel):
    total: int


@router.get("/assets/count", response_model=AssetCountOut)
async def count_assets(
    s: Read,
    maker: Maker,
    status: Literal["active", "archived"] = "active",
    kind: Literal["image", "logo", "video", "template", "audio"] | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    tag: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    licence: LicenceStateOut | None = None,
) -> AssetCountOut:
    """How many assets GET /assets finds with the same filters, on every page."""
    async with tenant_session(s.ctx, maker) as session:
        total = await assets.count_assets(
            session, s.brand_id, status=status, kind=kind, q=q, tag=tag, licence=licence
        )
    return AssetCountOut(total=total)


@router.post("/assets", response_model=AssetUploadStarted, status_code=201)
async def start_asset_upload(
    body: AssetUploadIn, s: Write, maker: Maker, store: Store, limits: Limits
) -> AssetUploadStarted:
    """A new asset and an upload ticket for its first version: POST the file to ``url``
    with ``fields``, then call ``.../complete``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        asset, version, upload = await assets.start_upload(
            session,
            s.ctx,
            store,
            limits,
            s.brand_id,
            title=body.title,
            kind=body.kind,
            tags=body.tags,
            filename=body.filename,
            content_type=body.content_type,
            size_bytes=body.size_bytes,
        )
        await session.refresh(asset)
        return AssetUploadStarted(
            asset=await _one(session, asset),
            version=AssetVersionOut.model_validate(version),
            upload=UploadTicket(url=upload.url, fields=upload.fields, expires_at=upload.expires_at),
        )


class RecordingUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)


@router.post("/starring-you/recording", response_model=AssetUploadStarted, status_code=201)
async def start_recording_upload(
    body: RecordingUploadIn, s: Write, maker: Maker, store: Store, limits: Limits
) -> AssetUploadStarted:
    """An upload ticket for the member's own voice recording (Starring You, ADR-045): one
    WAV file, checked like any upload, then used by ``POST .../starring-you``."""
    async with tenant_session(s.ctx, maker) as session:
        if await session.get(Brand, s.brand_id) is None:
            raise not_found("brand")
        asset, version, upload = await assets.start_upload(
            session, s.ctx, store, limits, s.brand_id, title="My voice recording",
            kind="audio", tags=["starring-you"], filename=body.filename,
            content_type="audio/wav", size_bytes=body.size_bytes, recording=True,
        )  # fmt: skip
        await session.refresh(asset)
        return AssetUploadStarted(
            asset=await _one(session, asset),
            version=AssetVersionOut.model_validate(version),
            upload=UploadTicket(url=upload.url, fields=upload.fields, expires_at=upload.expires_at),
        )


@router.get("/assets/{asset_id}", response_model=AssetDetailOut)
async def get_asset(asset_id: UUID, s: Read, maker: Maker) -> AssetDetailOut:
    async with tenant_session(s.ctx, maker) as session:
        asset = await assets.get_asset(session, s.brand_id, asset_id)
        rows = await assets.versions(session, asset.id)
        return AssetDetailOut(
            **(await _one(session, asset)).model_dump(),
            versions=[AssetVersionOut.model_validate(v) for v in rows],
        )


@router.post("/assets/{asset_id}/status", response_model=AssetOut)
async def set_asset_status(asset_id: UUID, body: AssetStatusIn, s: Write, maker: Maker) -> AssetOut:
    """Archive an asset (it leaves the library's default view; its versions are kept) or
    restore it."""
    async with tenant_session(s.ctx, maker) as session:
        asset = await assets.set_status(session, s.ctx, s.brand_id, asset_id, body.status)
        return await _one(session, asset)


@router.post("/assets/{asset_id}/licences", response_model=AssetLicenceOut, status_code=201)
async def record_asset_licence(
    asset_id: UUID, body: AssetLicenceIn, s: Write, maker: Maker
) -> AssetLicenceOut:
    """Record the terms the asset is used under. It becomes the asset's licence; earlier
    ones stay in its history."""
    async with tenant_session(s.ctx, maker) as session:
        row = await licences.record(
            session, s.ctx, s.brand_id, asset_id, licences.Terms(**body.model_dump())
        )
        await session.refresh(row)
        return AssetLicenceOut.model_validate(row)


@router.get("/assets/{asset_id}/licences", response_model=list[AssetLicenceOut])
async def list_asset_licences(asset_id: UUID, s: Read, maker: Maker) -> list[AssetLicenceOut]:
    """Newest first; the first is the asset's licence."""
    async with tenant_session(s.ctx, maker) as session:
        asset = await assets.get_asset(session, s.brand_id, asset_id)
        return [
            AssetLicenceOut.model_validate(r) for r in await licences.history(session, asset.id)
        ]


@router.post(
    "/assets/{asset_id}/versions", response_model=AssetVersionUploadStarted, status_code=201
)
async def start_version_upload(
    asset_id: UUID,
    body: AssetVersionUploadIn,
    s: Write,
    maker: Maker,
    store: Store,
    limits: Limits,
) -> AssetVersionUploadStarted:
    async with tenant_session(s.ctx, maker) as session:
        version, upload = await assets.start_version(
            session,
            s.ctx,
            store,
            limits,
            s.brand_id,
            asset_id,
            filename=body.filename,
            content_type=body.content_type,
            size_bytes=body.size_bytes,
        )
        return AssetVersionUploadStarted(
            version=AssetVersionOut.model_validate(version),
            upload=UploadTicket(url=upload.url, fields=upload.fields, expires_at=upload.expires_at),
        )


@router.post(
    "/asset-versions/{version_id}/complete", response_model=AssetVersionOut, status_code=202
)
async def complete_version_upload(
    version_id: UUID,
    s: Write,
    maker: Maker,
    store: Store,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> AssetVersionOut:
    """Checks run after the response; poll the version until it leaves ``verifying``."""
    async with tenant_session(s.ctx, maker) as session:
        version = await assets.complete_upload(session, s.ctx, store, s.brand_id, version_id)
        out = AssetVersionOut.model_validate(version)
    background.add_task(assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, version_id)
    return out


@router.post("/asset-versions/{version_id}/cancel", response_model=AssetVersionOut)
async def cancel_version_upload(
    version_id: UUID, s: Write, maker: Maker, store: Store
) -> AssetVersionOut:
    """The file never reached storage: the version ends as cancelled, and a new asset with
    nothing else in it is archived so the library lists no empty card."""
    async with tenant_session(s.ctx, maker) as session:
        version = await assets.cancel_upload(session, s.ctx, store, s.brand_id, version_id)
        return AssetVersionOut.model_validate(version)


@router.get("/asset-versions/{version_id}", response_model=AssetVersionOut)
async def get_asset_version(version_id: UUID, s: Read, maker: Maker) -> AssetVersionOut:
    async with tenant_session(s.ctx, maker) as session:
        return AssetVersionOut.model_validate(
            await assets.get_version(session, s.brand_id, version_id)
        )


@router.get("/asset-versions/{version_id}/download", response_model=DownloadOut)
async def download_asset_version(
    version_id: UUID, s: Read, maker: Maker, store: Store, response: Response
) -> DownloadOut:
    response.headers["Cache-Control"] = "no-store"
    async with tenant_session(s.ctx, maker) as session:
        url = await assets.download_url(session, store, s.brand_id, version_id, 300)
    return DownloadOut(url=url)


@router.post("/assets/generations", response_model=ImageGenerationOut, status_code=201)
async def generate_image(
    body: ImageGenerationIn,
    s: Write,
    maker: Maker,
    store: Store,
    media: Media,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> ImageGenerationOut:
    """Makes an image (201; the version is ``verifying`` until its checks finish) or
    returns the one made from the same request (``reused``). 503 ``no_media_provider``
    while none is chosen, 429 ``quota_exceeded``, 409 ``over_budget``, 422
    ``generation_rejected``, 503 ``generation_unavailable``."""
    async with tenant_session(s.ctx, maker) as session:
        prompt, negative = body.prompt, body.negative_prompt
        if body.brand_look is not False:
            card = await brand_card.load(session, s.brand_id)
            prompt = style.with_look(prompt, card.look, MAX_PROMPT)
            negative = style.with_avoid(negative, card.avoid, MAX_PROMPT)
        references = await generations.references_of(
            session,
            store,
            s.brand_id,
            body.reference_version_ids,
            generations.picked_choice(media, body.model, "picture") if media else None,
        )
        request = ImageRequest(
            prompt=prompt,
            aspect_ratio=body.aspect_ratio,
            negative_prompt=negative,
            seed=body.seed,
            output_format=body.output_format,
            references=references,
        )
        made = await generations.generate_image(
            session,
            s.ctx,
            media,
            store,
            s.brand_id,
            request,
            asset_id=body.asset_id,
            title=body.title,
            tags=body.tags,
            max_cost_nanos=None if body.max_cost_minor is None else body.max_cost_minor * 10**7,
            choice=body.model,
        )
        out = ImageGenerationOut(
            asset=await _one(session, made.asset),
            version=AssetVersionOut.model_validate(made.version),
            reused=made.reused,
            cost_nanos=made.cost_nanos,
            currency=made.currency,
        )
    if not made.reused:
        background.add_task(
            assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, made.version.id
        )
    return out


@router.post("/assets/templates", response_model=TemplateOut, status_code=201)
async def save_template(body: TemplateIn, s: Write, maker: Maker, store: Store) -> TemplateOut:
    """Keeps a layout as a template version (201, ``stored``) or returns the brand's version
    with the same layout (``reused``). 422 ``title_required``, ``not_a_template``; 409
    ``asset_archived``."""
    async with tenant_session(s.ctx, maker) as session:
        saved = await renders.save_template(
            session,
            s.ctx,
            store,
            s.brand_id,
            body.layout,
            asset_id=body.asset_id,
            title=body.title,
            tags=body.tags,
        )
        return TemplateOut(
            asset=await _one(session, saved.asset),
            version=AssetVersionOut.model_validate(saved.version),
            reused=saved.reused,
        )


@router.get("/asset-versions/{version_id}/layout", response_model=templates.Layout)
async def template_layout(
    version_id: UUID, s: Read, maker: Maker, store: Store
) -> templates.Layout:
    """A template version's layout, to edit and save as the next version."""
    async with tenant_session(s.ctx, maker) as session:
        _, _, layout = await renders.layout_of(session, store, s.brand_id, version_id)
        return layout


@router.post("/assets/renders", response_model=RenderOut, status_code=201)
async def render_template(
    body: RenderIn,
    s: Write,
    maker: Maker,
    store: Store,
    scanner: AvScanner,
    limits: Limits,
    background: BackgroundTasks,
) -> RenderOut:
    """Draws a template version with the inputs as a new image asset (201; ``verifying``
    until the upload checks finish) or returns the render of the same inputs (``reused``).
    422 ``inputs_invalid`` (slots unknown or required ones empty), ``inputs_unusable``
    (an image not stored, archived, of the wrong kind or without a licence valid today),
    ``text_overflow``, ``unreadable_image``; 404 when the template version is not the
    brand's."""
    async with tenant_session(s.ctx, maker) as session:
        made = await renders.render(
            session,
            s.ctx,
            store,
            s.brand_id,
            body.template_version_id,
            body.texts,
            body.images,
            title=body.title,
            tags=body.tags,
            max_image_bytes=limits.max_bytes,
            output_format=body.output_format,
        )
        out = RenderOut(
            asset=await _one(session, made.asset),
            version=AssetVersionOut.model_validate(made.version),
            reused=made.reused,
            findings=[RenderFindingOut(**f) for f in made.findings],
        )
    if not made.reused:
        background.add_task(
            assets.verify, maker, s.ctx, store, scanner, limits, s.brand_id, made.version.id
        )
    return out


class BrandLogoOut(BaseModel):
    url: str = Field(description="A short-lived link (an hour) to the picture.")
    source: Literal["library", "website"] = Field(
        description="library: a logo kept in the media library; website: the first logo the "
        "latest website scan found, until one is kept."
    )


@router.get("/logo", response_model=BrandLogoOut | None)
async def get_brand_logo(s: Read, maker: Maker, store: Store) -> BrandLogoOut | None:
    """The brand's logo for the app's top bar, or null when it has none yet."""
    async with tenant_session(s.ctx, maker) as session:
        found = await brand_logo.logo(session, store, s.brand_id)
        return BrandLogoOut(url=found.url, source=found.source) if found is not None else None
