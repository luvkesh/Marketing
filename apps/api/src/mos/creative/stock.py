"""Free stock libraries in the asset library (backlog 4.3.4): search photos, videos and
sounds, and keep a chosen one as a brand asset with its licence and credit recorded.

- Libraries are turned on by the platform's keys in settings; Openverse and Wikimedia
  Commons need none and are on unless turned off. Nothing here uses a tenant's
  credentials, and nothing is posted anywhere: searching and copying a file are reads.
- Answers are kept for 24 hours per library, kind, words and page (Pixabay asks for it;
  it also keeps us inside every library's rate limit). A library that is busy or down is
  reported as such next to the others' results, never as "no results".
- Keeping an item reads it again by id from its library (``Library.get``), so the file
  address and licence come from the library, not from the browser. The file is fetched
  from that library's own hosts only, then checked like an upload (type from the bytes,
  malware scan, size); see ``assets.verify``.
- The licence is recorded as the asset's current licence: ``public_domain`` for CC0 and
  public domain works, otherwise ``licensed`` naming the creator and library, the licence
  and its link, the credit line, and whether the credit must be shown. Keeping the same
  item again returns the brand's asset (reference ``stock:<library>:<kind>:<id>``).
"""

import asyncio
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import ConnectorError, RateLimitedError
from mos.connectors.stock import (
    KINDS,
    LICENCE_NAMES,
    PAGE_SIZE,
    Kind,
    Library,
    StockError,
    StockItem,
    StockPage,
    clean_query,
)
from mos.connectors.stock import download as stock_download
from mos.connectors.stock.coverr import Coverr
from mos.connectors.stock.freesound import Freesound
from mos.connectors.stock.openverse import Openverse
from mos.connectors.stock.pexels import Pexels
from mos.connectors.stock.pixabay import Pixabay
from mos.connectors.stock.unsplash import Unsplash
from mos.connectors.stock.wikimedia import Wikimedia
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, audio_inspect, generations, licences, video_inspect
from mos.creative import inspect as images
from mos.creative.models import AssetLicense, AssetVersion, CreativeAsset
from mos.creative.videos import MAX_VIDEO_BYTES

CACHE_SECONDS: Final = 24 * 60 * 60
CACHE_ENTRIES: Final = 2_000
MAX_PAGE: Final = 20
MAX_BYTES: Final[dict[Kind, int]] = {
    "photo": 25 * 1024 * 1024,
    "video": MAX_VIDEO_BYTES,
    "sound": 25 * 1024 * 1024,
}
ASSET_KIND: Final[dict[Kind, str]] = {"photo": "image", "video": "video", "sound": "audio"}
IMAGE_EXTENSIONS: Final = {images.PNG: "png", images.JPEG: "jpg", images.WEBP: "webp"}
SourceState = Literal["ok", "busy", "unavailable", "refused"]


@dataclass(frozen=True)
class StockKeys:
    """The platform's keys (settings ``stock_*``); a library without its key is off."""

    pexels: str | None = None
    unsplash: str | None = None
    unsplash_app: str = "autogrowx"
    pixabay: str | None = None
    coverr: str | None = None
    freesound: str | None = None
    openverse: bool = True
    openverse_token: str | None = None
    wikimedia: bool = True
    contact: str = "http://localhost:3000"  # the app's address; set from MOS_WEB_URL


def libraries(keys: StockKeys) -> dict[str, Library]:
    """The libraries that are on, in the order they are shown."""
    on: list[Library] = []
    if keys.pexels:
        on.append(Pexels(keys.pexels))
    if keys.unsplash:
        on.append(Unsplash(keys.unsplash, keys.unsplash_app))
    if keys.pixabay:
        on.append(Pixabay(keys.pixabay))
    if keys.coverr:
        on.append(Coverr(keys.coverr))
    if keys.openverse:
        on.append(Openverse(keys.openverse_token))
    if keys.wikimedia:
        on.append(Wikimedia(keys.contact))
    if keys.freesound:
        on.append(Freesound(keys.freesound))
    return {lib.name: lib for lib in on}


class _Cache:
    """Search answers by (library, kind, words, page), each kept ``CACHE_SECONDS``."""

    def __init__(self) -> None:
        self._rows: OrderedDict[tuple[str, str, str, int], tuple[float, StockPage]] = OrderedDict()

    def get(self, key: tuple[str, str, str, int]) -> StockPage | None:
        found = self._rows.get(key)
        if found is None or found[0] < time.monotonic():
            self._rows.pop(key, None)
            return None
        self._rows.move_to_end(key)
        return found[1]

    def put(self, key: tuple[str, str, str, int], page: StockPage) -> None:
        self._rows[key] = (time.monotonic() + CACHE_SECONDS, page)
        self._rows.move_to_end(key)
        while len(self._rows) > CACHE_ENTRIES:
            self._rows.popitem(last=False)

    def clear(self) -> None:
        self._rows.clear()


CACHE: Final = _Cache()


@dataclass(frozen=True)
class SourceResult:
    source: str
    state: SourceState
    has_more: bool
    retry_after_seconds: int | None = None


@dataclass(frozen=True)
class Results:
    items: list[StockItem]
    sources: list[SourceResult]


def _check_kind(kind: str) -> Kind:
    if kind not in KINDS:
        raise ProblemError(422, "validation_failed", "kind is photo, video or sound")
    return kind


async def _one(
    lib: Library, http: httpx.AsyncClient, query: str, kind: Kind, page: int
) -> tuple[StockPage | None, SourceResult]:
    key = (lib.name, kind, query.lower(), page)
    cached = CACHE.get(key)
    if cached is not None:
        return cached, SourceResult(lib.name, "ok", cached.has_more)
    try:
        found = await lib.search(http, query, kind, page)
    except RateLimitedError as exc:
        return None, SourceResult(lib.name, "busy", False, int(exc.retry_after_seconds))
    except ConnectorError as exc:
        state: SourceState = "unavailable" if exc.retryable else "refused"
        return None, SourceResult(lib.name, state, False)
    CACHE.put(key, found)
    return found, SourceResult(lib.name, "ok", found.has_more)


async def search(
    libs: Mapping[str, Library],
    http: httpx.AsyncClient,
    kind: str,
    query: str,
    *,
    source: str | None = None,
    page: int = 1,
) -> Results:
    """One page from one library, or from every library that has ``kind``, interleaved so
    each library's best results come first."""
    wanted = _check_kind(kind)
    words = clean_query(query)
    if not words:
        raise ProblemError(422, "query_required", "write what to look for")
    if not 1 <= page <= MAX_PAGE:
        raise ProblemError(422, "validation_failed", f"page is 1 to {MAX_PAGE}")
    if source is not None and source not in libs:
        raise ProblemError(404, "library_off", "that library is not turned on here")
    chosen = [libs[source]] if source else [lib for lib in libs.values() if wanted in lib.kinds]
    if source and wanted not in chosen[0].kinds:
        raise ProblemError(422, "kind_not_offered", f"{chosen[0].label} has no {wanted}s")
    answers = await asyncio.gather(*(_one(lib, http, words, wanted, page) for lib in chosen))
    lists = [found.items[:PAGE_SIZE] if found else [] for found, _ in answers]
    items = [
        row[i] for i in range(max(map(len, lists), default=0)) for row in lists if i < len(row)
    ]
    return Results(items, [state for _, state in answers])


def reference(source: str, kind: Kind, item_id: str) -> str:
    return f"stock:{source}:{kind}:{item_id}"


async def kept(
    session: AsyncSession, brand_id: UUID, source: str, kind: Kind, item_id: str
) -> tuple[CreativeAsset, AssetVersion] | None:
    """The brand's asset already copied from this item, with its newest version that is
    kept or being checked."""
    row = (
        await session.execute(
            select(CreativeAsset, AssetVersion)
            .join(AssetLicense, AssetLicense.asset_id == CreativeAsset.id)
            .join(AssetVersion, AssetVersion.asset_id == CreativeAsset.id)
            .where(
                CreativeAsset.brand_id == brand_id,
                AssetLicense.reference == reference(source, kind, item_id),
                AssetVersion.origin == "stock",
                AssetVersion.status.in_(("stored", "verifying")),
            )
            .order_by(AssetVersion.created_at.desc())
            .limit(1)
        )
    ).first()
    return None if row is None else (row[0], row[1])


@dataclass(frozen=True)
class Fetched:
    item: StockItem
    data: bytes
    mime: str


def _lib(libs: Mapping[str, Library], source: str, kind: Kind) -> Library:
    lib = libs.get(source)
    if lib is None:
        raise ProblemError(404, "library_off", "that library is not turned on here")
    if kind not in lib.kinds:
        raise ProblemError(422, "kind_not_offered", f"{lib.label} has no {kind}s")
    return lib


def _detect(kind: Kind, data: bytes) -> str:
    try:
        if kind == "photo":
            return images.detect(data)
        if kind == "video":
            return video_inspect.detect(data)
        return audio_inspect.detect(data)
    except images.InspectError as exc:
        raise ProblemError(
            502,
            "stock_file_unusable",
            "the library's file is not a type we keep",
            {"code": exc.code},
        ) from None


async def fetch(
    libs: Mapping[str, Library], http: httpx.AsyncClient, source: str, kind: str, item_id: str
) -> Fetched:
    """Reads the item again from its library and fetches its file (outside any database
    transaction: this can take a while)."""
    wanted = _check_kind(kind)
    lib = _lib(libs, source, wanted)
    try:
        item = await lib.get(http, wanted, item_id)
    except RateLimitedError:
        raise ProblemError(429, "library_busy", f"{lib.label} is busy; try again soon") from None
    except ConnectorError:
        raise ProblemError(
            503, "library_unavailable", f"{lib.label} did not answer; try again soon"
        ) from None
    if item is None:
        raise ProblemError(404, "stock_item_not_found", f"{lib.label} has no such item we can use")
    try:
        data = await stock_download.fetch(http, item.file.url, lib.file_hosts, MAX_BYTES[wanted])
    except StockError as exc:
        status = 413 if exc.code == "file_too_large" else 502
        raise ProblemError(status, exc.code, "the library's file could not be copied") from None
    return Fetched(item, data, _detect(wanted, data))


def _terms(item: StockItem, label: str) -> licences.Terms:
    needs = (
        "The credit must be shown with the post"
        if item.credit_required
        else ("A credit is not required but is welcome")
    )
    basis = "public_domain" if item.licence in {"cc0", "pdm"} else "licensed"
    licensor = f"{item.creator} ({label})" if item.creator else label
    return licences.Terms(
        basis=basis,
        licensor=licensor,
        terms=(
            f"{LICENCE_NAMES[item.licence]}: {item.licence_url}\nCredit: {item.credit}\n{needs}."
        ),
        scope="Commercial use and changes allowed by the licence",
        source_url=item.page_url[:2000],
        reference=reference(item.source, item.kind, item.id),
    )


@dataclass(frozen=True)
class Kept:
    asset: CreativeAsset
    version: AssetVersion
    licence: AssetLicense | None
    reused: bool


async def keep(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    libs: Mapping[str, Library],
    brand_id: UUID,
    fetched: Fetched,
    *,
    title: str | None = None,
    tags: list[str] | None = None,
) -> Kept:
    """Adds the fetched file as a new asset (``verifying``: run ``assets.verify`` after
    commit) with its licence, or returns the brand's earlier copy of the same item."""
    item = fetched.item
    earlier = await kept(session, brand_id, item.source, item.kind, item.id)
    if earlier is not None:
        return Kept(earlier[0], earlier[1], None, True)
    lib = _lib(libs, item.source, item.kind)
    asset = await generations.target(
        session,
        ctx,
        brand_id,
        None,
        title or item.title,
        [*(tags or []), "stock", lib.label.lower()],
        kind=ASSET_KIND[item.kind],
    )
    last = await session.scalar(
        select(func.max(AssetVersion.version)).where(AssetVersion.asset_id == asset.id)
    )
    ext = (
        IMAGE_EXTENSIONS.get(fetched.mime)
        or audio_inspect.EXTENSIONS.get(fetched.mime)
        or ("mp4" if fetched.mime == video_inspect.MP4 else "bin")
    )
    actor_type, actor_id = assets.actor(ctx)
    version_id = uuid7()
    version = AssetVersion(
        id=version_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        asset_id=asset.id,
        version=(last or 0) + 1,
        origin="stock",
        status="verifying",
        filename=f"{item.source}-{item.id}.{ext}"[:255],
        declared_type=fetched.mime,
        size_bytes=len(fetched.data),
        storage_key=assets.storage_key(ctx.org_id, brand_id, asset.id, version_id),
        similar_to=[],
        scan_status="pending",
        created_by_type=actor_type,
        created_by_id=actor_id,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await store.put_once(version.storage_key, fetched.data, fetched.mime)
    licence = await licences.record(session, ctx, brand_id, asset.id, _terms(item, lib.label))
    await audit.record(
        session,
        ctx,
        "asset_version.stock_copied",
        "asset_version",
        version.id,
        {
            "brand_id": str(brand_id),
            "asset_id": str(asset.id),
            "library": item.source,
            "item_id": item.id,
            "kind": item.kind,
            "licence": item.licence,
            "credit_required": item.credit_required,
            "page_url": item.page_url,
            "size_bytes": len(fetched.data),
        },
    )
    return Kept(asset, version, licence, False)


async def report_chosen(
    libs: Mapping[str, Library], http: httpx.AsyncClient, item: StockItem
) -> bool:
    """Tells the library its item was used, where its guidelines ask (Unsplash). Best
    effort, after the copy is saved: a failure does not undo the copy."""
    lib = libs.get(item.source)
    if lib is None:
        return False
    try:
        await lib.chosen(http, item)
    except ConnectorError:
        return False
    return True
