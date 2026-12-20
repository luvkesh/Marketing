"""The brand's logo for the app's top bar, where the account button shows it.

The logo a person keeps wins: the newest active ``logo`` asset in the media library whose
newest stored version passed its checks. Before one is kept, the first logo the brand's
latest website scan found and copied (``mos.research.scan_pictures``) stands in. Without
either there is none and the app shows its plain account icon. Reading only.
"""

from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.storage import ObjectStore
from mos.creative import assets
from mos.creative.models import AssetVersion, CreativeAsset
from mos.research import scan_pictures
from mos.research.models import BrandScan, BrandScanPicture

LINK_SECONDS: Final = 3600


@dataclass(frozen=True)
class Logo:
    url: str
    source: Literal["library", "website"]


async def logo(session: AsyncSession, store: ObjectStore, brand_id: UUID) -> Logo | None:
    version_id = await session.scalar(
        select(AssetVersion.id)
        .join(CreativeAsset, CreativeAsset.id == AssetVersion.asset_id)
        .where(
            CreativeAsset.brand_id == brand_id,
            CreativeAsset.kind == "logo",
            CreativeAsset.status == "active",
            AssetVersion.status == "stored",
            AssetVersion.detected_type.is_not(None),
        )
        .order_by(CreativeAsset.created_at.desc(), AssetVersion.version.desc())
        .limit(1)
    )
    if version_id is not None:
        url = await assets.download_url(session, store, brand_id, version_id, LINK_SECONDS)
        return Logo(url, "library")
    scan = await session.scalar(
        select(BrandScan)
        .where(BrandScan.brand_id == brand_id, BrandScan.status == "scanned")
        .order_by(BrandScan.created_at.desc(), BrandScan.id.desc())
        .limit(1)
    )
    if scan is None:
        return None
    order = [str(x.get("url")) for x in (scan.found or {}).get("logos") or []]
    if not order:
        return None
    copies = {
        row.url: row
        for row in await session.scalars(
            select(BrandScanPicture).where(
                BrandScanPicture.brand_scan_id == scan.id,
                BrandScanPicture.status == "stored",
                BrandScanPicture.url.in_(order),
            )
        )
    }
    for address in order:
        row = copies.get(address)
        if row is not None and row.storage_key is not None and row.media_type is not None:
            url = await store.presign_download(
                row.storage_key,
                scan_pictures.filename(row.media_type),
                row.media_type,
                LINK_SECONDS,
            )
            return Logo(url, "website")
    return None
