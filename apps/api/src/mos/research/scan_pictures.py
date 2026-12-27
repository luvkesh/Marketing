"""Our own copies of the logos and photos a website scan found (backlog 1.4.7, setup).

Setup shows the pictures a scan found so a person can pick what looks like them. Shown from
the website itself, many never appear: a site may refuse pictures shown on other sites, or
move them. So after a scan the ``BrandScan`` workflow calls ``copy``: on the connectors pool
it fetches each picture once with the same fetcher as any page (robots.txt, public addresses
only, at most 2 MB), keeps PNG, JPEG and WebP files whose first bytes say so (never SVG,
which can carry scripts) and that the malware scanner passes (the same scanner as uploads;
a picture it flags, or that it cannot scan, is not kept: it fails closed), and stores each
as a ``brand_scan_picture`` with its object. The
API then hands out short-lived links to these copies (``links``); a picture not copied is
shown from the site as before. A copy is not brand knowledge and not in the media library:
keeping a picture still copies it there (``mos.creative.site_media``). Reading public
pictures changes nothing outside, so this is not an Action Gateway action. Each run is
audited.
"""

import contextlib
import hashlib
import time
from collections.abc import Callable
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.malware import ScanError, Scanner
from mos.core.storage import ObjectExistsError, ObjectStore
from mos.research.fetch import FetchRefusedError, FetchUnavailableError, PageFetcher
from mos.research.models import BrandScan, BrandScanPicture

PICTURE_TYPES: Final = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/webp": "image/webp",
}
# Stop copying after this long: what is left is shown from the site.
TIME_LIMIT_SECONDS: Final = 180.0
LINK_SECONDS: Final = 3600
NOT_A_PICTURE: Final = "not_a_picture"
UNAVAILABLE: Final = "unavailable"
MALWARE: Final = "malware_detected"
SCAN_UNAVAILABLE: Final = "scan_unavailable"


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def looks_like(media_type: str, body: bytes) -> bool:
    """The file's first bytes match the type the site sent."""
    if media_type == "image/png":
        return body.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/jpeg":
        return body.startswith(b"\xff\xd8\xff")
    if media_type == "image/webp":
        return len(body) >= 12 and body[:4] == b"RIFF" and body[8:12] == b"WEBP"
    return False


def filename(media_type: str) -> str:
    """What a copy is called when downloaded."""
    return f"picture.{media_type.rsplit('/', 1)[-1]}"


def storage_key(org_id: UUID, brand_id: UUID, scan_id: UUID, body: bytes) -> str:
    digest = hashlib.sha256(body).hexdigest()
    return f"org/{org_id}/brand/{brand_id}/research/brand-scans/{scan_id}/pictures/{digest}"


def wanted(scan: BrandScan) -> list[str]:
    """The scan's logos, then its photos, each address once."""
    found = scan.found or {}
    urls = [str(x["url"]) for x in (found.get("logos") or []) + (found.get("images") or [])]
    return list(dict.fromkeys(u for u in urls if u.startswith(("https://", "http://"))))


async def copy(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    fetcher: PageFetcher,
    org_id: UUID,
    scan_id: UUID,
    *,
    scanner: Scanner | None,
    beat: Callable[[], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Copies each picture of the scan not tried yet; returns how many were stored. Run again,
    it tries only what is left. Without a ``scanner`` nothing is stored (fail closed)."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        scan = await session.get(BrandScan, scan_id)
        if scan is None or scan.status != "scanned":
            return 0
        brand_id = scan.brand_id
        tried = set(
            await session.scalars(
                select(BrandScanPicture.url).where(BrandScanPicture.brand_scan_id == scan_id)
            )
        )
        todo = [u for u in wanted(scan) if u not in tried]
    if not todo:
        return 0
    started = clock()
    stored = refused = 0
    for url in todo:
        if clock() - started > TIME_LIMIT_SECONDS:
            break
        if beat is not None:
            beat()
        row = BrandScanPicture(
            organization_id=org_id, brand_id=brand_id, brand_scan_id=scan_id, url=url[:2000]
        )
        try:
            page = await fetcher.fetch(url, types=PICTURE_TYPES)
        except FetchRefusedError as err:
            row.status, row.reason = "refused", err.code[:40]
        except FetchUnavailableError:
            row.status, row.reason = "refused", UNAVAILABLE
        else:
            refusal = (
                await _scan_refusal(scanner, page.body)
                if looks_like(page.media_type, page.body)
                else NOT_A_PICTURE
            )
            if refusal is None:
                key = storage_key(org_id, brand_id, scan_id, page.body)
                # Already there: the same file, stored by an earlier try.
                with contextlib.suppress(ObjectExistsError):
                    await store.put_once(key, page.body, page.media_type)
                row.status, row.storage_key = "stored", key
                row.media_type, row.size_bytes = page.media_type, len(page.body)
            else:
                row.status, row.reason = "refused", refusal
        async with tenant_session(ctx, maker) as session:
            try:
                async with session.begin_nested():
                    session.add(row)
                    await session.flush()
            except IntegrityError:  # recorded at the same moment by a retry
                continue
        if row.status == "stored":
            stored += 1
        else:
            refused += 1
    async with tenant_session(ctx, maker) as session:
        await audit.record(
            session,
            ctx,
            "research.brand_scan_pictures_copied",
            "brand_scan",
            scan_id,
            {"brand_id": str(brand_id), "stored": stored, "refused": refused},
        )
    return stored


async def _scan_refusal(scanner: Scanner | None, body: bytes) -> str | None:
    """Why the malware check refuses the picture, or ``None`` when it may be kept. A scanner
    that is missing or gives no verdict refuses, as for uploads."""
    if scanner is None:
        return SCAN_UNAVAILABLE
    try:
        result = await scanner.scan(body)
    except ScanError:
        return SCAN_UNAVAILABLE
    return MALWARE if result.verdict == "infected" else None


async def links(session: AsyncSession, store: ObjectStore, scan_id: UUID) -> dict[str, str]:
    """Short-lived links to the scan's stored copies, by the address on the site."""
    rows = await session.scalars(
        select(BrandScanPicture)
        .where(BrandScanPicture.brand_scan_id == scan_id, BrandScanPicture.status == "stored")
        .order_by(BrandScanPicture.id)
    )
    out: dict[str, str] = {}
    for row in rows:
        if row.storage_key is None or row.media_type is None:
            continue
        out[row.url] = await store.presign_download(
            row.storage_key, filename(row.media_type), row.media_type, LINK_SECONDS
        )
    return out
