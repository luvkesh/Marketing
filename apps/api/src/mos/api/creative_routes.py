"""The asset library (backlog 4.3.1): upload, verify, license, list and download a brand's
assets."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.creative import assets, licences
from mos.creative.inspect import IMAGE_TYPES
from mos.creative.models import MAX_TAGS, AssetLicense, AssetVersion, CreativeAsset
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["assets"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]

ImageType = Literal["image/png", "image/jpeg", "image/webp"]
assert set(IMAGE_TYPES) == {"image/png", "image/jpeg", "image/webp"}  # noqa: S101
Tag = Annotated[str, Field(min_length=1, max_length=50)]


class AssetUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["image", "logo"] = "image"
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS)
    filename: str = Field(min_length=1, max_length=255)
    content_type: ImageType
    size_bytes: int = Field(gt=0)


class AssetVersionUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    content_type: ImageType
    size_bytes: int = Field(gt=0)


class AssetVersionOut(BaseModel):
    """A version's bytes and checks. ``status`` ``duplicate`` names the kept version with
    the same bytes in ``duplicate_of_id``; ``similar_to`` lists kept versions of the brand
    whose images look almost the same."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    asset_id: UUID
    version: int
    origin: Literal["uploaded", "generated", "rendered"]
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
    kind: Literal["image", "logo", "video", "template"]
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
    kind: Literal["image", "logo", "video", "template"] | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    tag: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    licence: LicenceStateOut | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AssetOut]:
    """Newest first; ``q`` matches the title or a tag; ``licence`` keeps assets whose
    licence is in that state today."""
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
        )
        ids = [a.id for a in rows]
        current = await assets.current_versions(session, ids)
        current_licences = await licences.current(session, ids)
        on = await licences.today(session, s.brand_id)
        return [_asset_out(a, current.get(a.id), current_licences.get(a.id), on) for a in rows]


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
