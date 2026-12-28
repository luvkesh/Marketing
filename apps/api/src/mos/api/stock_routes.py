"""Free stock libraries (backlog 4.3.4): which libraries are on, search them, and keep a
chosen photo, video or sound in the brand's asset library with its licence."""

from collections.abc import Mapping
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from mos.api.creative_routes import AssetOut, AssetVersionOut, Tag, _one
from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.api.knowledge_routes import AvScanner, Limits
from mos.connectors.stock import LICENCE_NAMES, MAX_QUERY, Kind, Library, StockItem
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.creative import assets, stock
from mos.creative.models import MAX_TAGS
from mos.creative.videos import MAX_VIDEO_BYTES
from mos.knowledge.documents import UploadLimits

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/stock", tags=["stock"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
KindIn = Literal["photo", "video", "sound"]
LicenceOut = Literal["pexels", "unsplash", "pixabay", "coverr", "cc0", "pdm", "cc-by"]


def keys_from(settings: Settings) -> stock.StockKeys:
    def value(key: object) -> str | None:
        secret = getattr(key, "get_secret_value", None)
        return str(secret()) if callable(secret) else None

    return stock.StockKeys(
        pexels=value(settings.stock_pexels_key),
        unsplash=value(settings.stock_unsplash_key),
        unsplash_app=settings.stock_unsplash_app,
        pixabay=value(settings.stock_pixabay_key),
        coverr=value(settings.stock_coverr_key),
        freesound=value(settings.stock_freesound_key),
        openverse=settings.stock_openverse,
        openverse_token=value(settings.stock_openverse_token),
        wikimedia=settings.stock_wikimedia,
        contact=settings.stock_contact or settings.web_base,
    )


def get_libraries(request: Request) -> Mapping[str, Library]:
    libs: Mapping[str, Library] = request.app.state.stock_libraries
    return libs


def get_http(request: Request) -> httpx.AsyncClient:
    http: httpx.AsyncClient = request.app.state.stock_http
    return http


Libraries = Annotated[Mapping[str, Library], Depends(get_libraries)]
Http = Annotated[httpx.AsyncClient, Depends(get_http)]


class StockSourceOut(BaseModel):
    name: str
    label: str
    kinds: list[KindIn]
    home_url: str


class StockItemOut(BaseModel):
    """One result. ``preview_url`` is the library's own address (shown as is, as its
    guidelines ask); keeping the item copies its file into the brand's library."""

    source: str
    id: str
    kind: KindIn
    title: str
    preview_url: str | None
    page_url: str
    creator: str | None
    creator_url: str | None
    licence: LicenceOut
    licence_name: str
    licence_url: str
    credit: str
    credit_required: bool = Field(description="The licence asks for this credit with the post.")
    width: int | None
    height: int | None
    duration_ms: int | None = Field(description="As the library gives it; none when it does not.")


class StockSourceStateOut(BaseModel):
    source: str
    label: str
    state: Literal["ok", "busy", "unavailable", "refused"] = Field(
        description="busy: rate limited (retry_after_seconds); unavailable: did not answer; "
        "refused: our key was not accepted."
    )
    has_more: bool
    retry_after_seconds: int | None


class StockSearchOut(BaseModel):
    kind: KindIn
    query: str
    page: int
    items: list[StockItemOut]
    sources: list[StockSourceStateOut]


class StockImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=20)
    kind: KindIn
    id: str = Field(min_length=1, max_length=100)
    title: str | None = Field(default=None, max_length=200)
    tags: list[Tag] = Field(default_factory=list, max_length=MAX_TAGS - 2)


class StockImportOut(BaseModel):
    asset: AssetOut
    version: AssetVersionOut
    reused: bool = Field(description="The brand already kept this item; nothing was copied.")
    credit: str | None
    credit_required: bool | None


def _item_out(item: StockItem) -> StockItemOut:
    return StockItemOut(
        source=item.source,
        id=item.id,
        kind=item.kind,
        title=item.title,
        preview_url=item.preview_url,
        page_url=item.page_url,
        creator=item.creator,
        creator_url=item.creator_url,
        licence=item.licence,
        licence_name=LICENCE_NAMES[item.licence],
        licence_url=item.licence_url,
        credit=item.credit,
        credit_required=item.credit_required,
        width=item.file.width,
        height=item.file.height,
        duration_ms=item.duration_ms,
    )


@router.get("/sources", response_model=list[StockSourceOut])
async def list_sources(s: Read, libs: Libraries) -> list[StockSourceOut]:
    """The libraries turned on here, in the order they are shown."""
    return [
        StockSourceOut(name=lib.name, label=lib.label, kinds=list(lib.kinds), home_url=lib.home_url)
        for lib in libs.values()
    ]


@router.get("/search", response_model=StockSearchOut)
async def search_stock(
    s: Write,
    libs: Libraries,
    http: Http,
    kind: KindIn,
    q: Annotated[str, Query(min_length=1, max_length=MAX_QUERY)],
    source: Annotated[str | None, Query(max_length=20)] = None,
    page: Annotated[int, Query(ge=1, le=stock.MAX_PAGE)] = 1,
) -> StockSearchOut:
    """One page of results from one library, or from every library that has ``kind``.
    Only items a business may use commercially and change are listed. 422
    ``query_required``, ``kind_not_offered``; 404 ``library_off``."""
    found = await stock.search(libs, http, kind, q, source=source, page=page)
    return StockSearchOut(
        kind=kind,
        query=q,
        page=page,
        items=[_item_out(i) for i in found.items],
        sources=[
            StockSourceStateOut(
                source=r.source,
                label=libs[r.source].label,
                state=r.state,
                has_more=r.has_more,
                retry_after_seconds=r.retry_after_seconds,
            )
            for r in found.sources
        ],
    )


def _limits(kind: Kind, limits: UploadLimits) -> UploadLimits:
    if kind == "video":
        return UploadLimits(MAX_VIDEO_BYTES, limits.url_ttl_seconds)
    return UploadLimits(max(limits.max_bytes, stock.MAX_BYTES[kind]), limits.url_ttl_seconds)


@router.post("/imports", response_model=StockImportOut, status_code=201)
async def import_stock(
    body: StockImportIn,
    s: Write,
    maker: Maker,
    store: Store,
    scanner: AvScanner,
    limits: Limits,
    libs: Libraries,
    http: Http,
    background: BackgroundTasks,
) -> StockImportOut:
    """Copies the item's file into the brand's library as a new asset with its licence
    (201; the version is ``verifying`` until its checks finish), or returns the brand's
    earlier copy (``reused``). 404 ``library_off``, ``stock_item_not_found``; 429
    ``library_busy``; 503 ``library_unavailable``; 413 ``file_too_large``; 502
    ``file_host_refused``, ``file_unavailable``, ``stock_file_unusable``."""
    async with tenant_session(s.ctx, maker) as session:
        earlier = await stock.kept(session, s.brand_id, body.source, body.kind, body.id)
        if earlier is not None:
            return StockImportOut(
                asset=await _one(session, earlier[0]),
                version=AssetVersionOut.model_validate(earlier[1]),
                reused=True,
                credit=None,
                credit_required=None,
            )
    fetched = await stock.fetch(libs, http, body.source, body.kind, body.id)
    async with tenant_session(s.ctx, maker) as session:
        made = await stock.keep(
            session, s.ctx, store, libs, s.brand_id, fetched, title=body.title, tags=body.tags
        )
        out = StockImportOut(
            asset=await _one(session, made.asset),
            version=AssetVersionOut.model_validate(made.version),
            reused=made.reused,
            credit=None if made.reused else fetched.item.credit,
            credit_required=None if made.reused else fetched.item.credit_required,
        )
    if not made.reused:
        background.add_task(
            assets.verify,
            maker,
            s.ctx,
            store,
            scanner,
            _limits(body.kind, limits),
            s.brand_id,
            made.version.id,
        )
        background.add_task(stock.report_chosen, libs, http, fetched.item)
    return out
