"""Pictures from the business's own website into the media library (backlog 1.4.7 part 4).

A person keeps photos and logos a website scan found (``mos.research.brand_scan.keep``);
each is listed on the scan (``applied["media"]``) as ``requested``. The ``BrandScanMedia``
workflow then fetches each one once on the connectors pool (``fetch``: the same fetcher as
any page: public addresses only, at most 2 MB, PNG, JPEG or WebP only) and
keeps it as the first version of a new asset (kind ``image`` or ``logo``, origin
``uploaded``, in the person's name, tagged ``website``), which then goes through the same
checks as an upload (type, malware, hash, size, similar images) on the agents pool. A
picture that cannot be fetched is listed as ``refused`` with the reason.

robots.txt (ADR-040, the owner's choice): many sites keep robots out of the folder their
pictures are served from. A picture a person ticked is fetched whatever robots.txt says,
because one file a person asked for is not crawling; the audit event of the asset says so
(``robots_txt: set_aside_for_person``). A scan that shows pictures before anyone picks one
(``mos.research.scan_pictures``) still obeys robots.txt.

A website's pictures are not always the business's to reuse (stock photos are often
licensed for the site only), so a licence is recorded only when the person said the
pictures are their own (basis ``owned``, with the address it came from). Without one, QA
stops the asset from being published until a licence is recorded (``licences_valid``).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import assets, licences
from mos.creative.inspect import IMAGE_TYPES
from mos.creative.models import AssetVersion, CreativeAsset
from mos.iam import service as iam
from mos.research.fetch import FetchRefusedError, FetchUnavailableError, PageFetcher
from mos.research.models import BrandScan

IMAGE_FETCH_TYPES: Final = {t: t for t in IMAGE_TYPES}
EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
TAG: Final = "website"


@dataclass(frozen=True)
class Fetched:
    """The versions still to check, and how many pictures could not be fetched."""

    version_ids: list[UUID]
    refused: int


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _title(item: dict[str, Any]) -> str:
    alt = " ".join(str(item.get("alt") or "").split())
    if alt:
        return alt[:200]
    name = urlsplit(str(item["url"])).path.rstrip("/").rsplit("/", 1)[-1]
    return (name or "Picture from the website")[:200]


async def _waiting(
    maker: async_sessionmaker[AsyncSession], org_id: UUID, scan_id: UUID
) -> tuple[UUID, UUID | None, list[dict[str, Any]]]:
    async with tenant_session(_system(org_id), maker) as session:
        scan = await session.get(BrandScan, scan_id)
        if scan is None:
            raise not_found("brand scan")
        media = [dict(m) for m in scan.applied.get("media") or []]
        return scan.brand_id, scan.applied_by, [m for m in media if m.get("status") == "requested"]


async def _unchecked(
    maker: async_sessionmaker[AsyncSession], org_id: UUID, scan_id: UUID
) -> list[UUID]:
    """The copies still to check, those an earlier try of the same run made included."""
    async with tenant_session(_system(org_id), maker) as session:
        scan = await session.get(BrandScan, scan_id)
        media = (scan.applied.get("media") or []) if scan else []
        copied = [UUID(str(m["version_id"])) for m in media if m.get("version_id")]
        waiting = set(
            await session.scalars(
                select(AssetVersion.id).where(
                    AssetVersion.id.in_(copied), AssetVersion.status == "verifying"
                )
            )
        )
        return [v for v in copied if v in waiting]


async def _record(session: AsyncSession, scan_id: UUID, url: str, fields: dict[str, Any]) -> None:
    scan = await session.get(BrandScan, scan_id, with_for_update=True)
    if scan is None:
        raise not_found("brand scan")
    kept = dict(scan.applied)
    kept["media"] = [
        {**m, **fields} if m.get("url") == url and m.get("status") == "requested" else m
        for m in kept.get("media") or []
    ]
    scan.applied = kept
    await session.flush()


async def fetch(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    fetcher: PageFetcher,
    org_id: UUID,
    scan_id: UUID,
    *,
    last_try: bool = False,
) -> Fetched:
    """Fetches each picture still ``requested`` on the scan and keeps it as a new asset,
    ``verifying``. Run again, it fetches only what is still requested.

    A picture whose site is down for now does not hold up the others: they are copied, and
    then ``FetchUnavailableError`` is raised so the caller tries again. On the ``last_try``
    it is listed as ``refused`` (``unavailable``) instead, and can be ticked again."""
    brand_id, person, waiting = await _waiting(maker, org_id, scan_id)
    if person is None:
        return Fetched([], 0)
    async with tenant_session(_system(org_id), maker) as session:
        ctx = await iam.context_for(session, org_id, person)
    refused = 0
    down: FetchUnavailableError | None = None
    for item in waiting:
        url = str(item["url"])
        try:
            # Every line here is a picture a person ticked, never one we chose (ADR-040).
            page = await fetcher.fetch(url, types=IMAGE_FETCH_TYPES, waive_robots=True)
        except FetchRefusedError as err:
            refused += 1
            async with tenant_session(ctx, maker) as session:
                await _record(session, scan_id, url, {"status": "refused", "reason": err.code})
            continue
        except FetchUnavailableError as err:
            if not last_try:
                down = down or err
                continue
            refused += 1
            async with tenant_session(ctx, maker) as session:
                await _record(session, scan_id, url, {"status": "refused", "reason": "unavailable"})
            continue
        async with tenant_session(ctx, maker) as session:
            asset = CreativeAsset(
                organization_id=org_id,
                brand_id=brand_id,
                kind="logo" if item.get("kind") == "logo" else "image",
                title=_title(item),
                tags=[TAG],
                status="active",
                data_realm="live",
                created_by_type=ctx.actor_type,
                created_by_id=ctx.actor_id,
            )
            session.add(asset)
            await session.flush()
            version_id = uuid7()
            version = AssetVersion(
                id=version_id,
                organization_id=org_id,
                brand_id=brand_id,
                asset_id=asset.id,
                version=1,
                origin="uploaded",
                status="verifying",
                filename=f"website-{version_id.hex[-8:]}.{EXTENSIONS[page.media_type]}",
                declared_type=page.media_type,
                size_bytes=len(page.body),
                storage_key=assets.storage_key(org_id, brand_id, asset.id, version_id),
                similar_to=[],
                scan_status="pending",
                created_by_type=ctx.actor_type,
                created_by_id=ctx.actor_id,
                created_at=datetime.now(UTC),
            )
            session.add(version)
            await session.flush()
            await store.put_once(version.storage_key, page.body, page.media_type)
            await audit.record(
                session,
                ctx,
                "creative_asset.created",
                "creative_asset",
                asset.id,
                {
                    "brand_id": str(brand_id),
                    "kind": asset.kind,
                    "from_url": page.url[:500],
                    **({"robots_txt": "set_aside_for_person"} if page.robots_waived else {}),
                },
            )
            if item.get("owned"):
                await licences.record(
                    session,
                    ctx,
                    brand_id,
                    asset.id,
                    licences.Terms(
                        basis="owned",
                        terms="The business said this picture from its own website is its own.",
                        source_url=page.url[:2000],
                    ),
                )
            await _record(
                session,
                scan_id,
                url,
                {"status": "copied", "asset_id": str(asset.id), "version_id": str(version_id)},
            )
    if down is not None:
        raise down
    return Fetched(await _unchecked(maker, org_id, scan_id), refused)
