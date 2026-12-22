"""What scans of the brand's own website found (backlog 1.4.7): the latest scan, earlier
ones and one by id, and keeping what a person picks from one. Reading needs
``knowledge.read``; keeping needs ``guidelines.write`` (and ``catalog.write`` for
products). A scan is made by the worker when a read of the site finishes; a person asks
for a fresh one by reading the site again (``POST .../research/site-reads``, owners only),
which is what Refresh does."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, Store, brand_scope
from mos.core.db import tenant_session
from mos.core.storage import ObjectStore
from mos.research import brand_scan as scans
from mos.research import scan_pictures
from mos.research.models import BrandScan
from mos.tenancy.models import Organization

router = APIRouter(
    prefix="/api/v1/orgs/{org_id}/brands/{brand_id}/brand-scans", tags=["brand-scans"]
)
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Keep = Annotated[BrandScope, Depends(brand_scope("guidelines.write"))]


class BrandScanTextOut(BaseModel):
    text: str
    page: str = Field(description="The page it was read from.")


class BrandScanColorOut(BaseModel):
    hex: str = Field(description="As #rrggbb.")
    uses: int = Field(description="How often the site's styles use it.")
    role: Literal["theme", "brand", "neutral"] = Field(
        description="theme: the site names it as its theme colour; neutral: a grey, near white "
        "or near black."
    )


class BrandScanFontOut(BaseModel):
    family: str
    uses: int


class BrandScanLogoOut(BaseModel):
    url: str
    kind: Literal["jsonld", "img", "touch_icon", "icon"]
    page: str


class BrandScanImageOut(BaseModel):
    url: str
    alt: str | None
    page: str


class BrandScanProductOut(BaseModel):
    key: str = Field(description="What identifies it between scans: its address, else its name.")
    name: str
    description: str | None
    image: str | None
    sku: str | None
    url: str | None
    price_minor: int | None = Field(description="In minor units of currency; null if not shown.")
    currency: str | None
    page: str


class BrandScanSocialOut(BaseModel):
    platform: str
    url: str


class BrandScanFoundOut(BaseModel):
    """What the scan read from the site. Empty for a failed scan."""

    name: BrandScanTextOut | None = None
    tagline: BrandScanTextOut | None = None
    description: BrandScanTextOut | None = None
    colors: list[BrandScanColorOut] = []
    fonts: list[BrandScanFontOut] = []
    logos: list[BrandScanLogoOut] = []
    images: list[BrandScanImageOut] = []
    products: list[BrandScanProductOut] = []
    socials: list[BrandScanSocialOut] = []
    languages: list[str] = Field(
        default=[], description="Language codes the pages declare, such as en or hi."
    )
    kinds: list[str] = Field(
        default=[], description="schema.org types of the business, such as TravelAgency."
    )
    countries: list[str] = Field(
        default=[], description="Two-letter country codes from the site's address or area served."
    )
    stylesheets_read: int = 0


class BrandScanTextChangeOut(BaseModel):
    before: str | None
    after: str | None


class BrandScanProductChangeOut(BaseModel):
    before: BrandScanProductOut
    after: BrandScanProductOut


class BrandScanChangesOut(BaseModel):
    """What changed on the site since the previous scan; a kind that did not change is
    left out."""

    name: BrandScanTextChangeOut | None = None
    tagline: BrandScanTextChangeOut | None = None
    description: BrandScanTextChangeOut | None = None
    colors_added: list[BrandScanColorOut] = []
    colors_removed: list[BrandScanColorOut] = []
    fonts_added: list[BrandScanFontOut] = []
    fonts_removed: list[BrandScanFontOut] = []
    logos_added: list[BrandScanLogoOut] = []
    logos_removed: list[BrandScanLogoOut] = []
    images_added: list[BrandScanImageOut] = []
    images_removed: list[BrandScanImageOut] = []
    products_added: list[BrandScanProductOut] = []
    products_removed: list[BrandScanProductOut] = []
    products_repriced: list[BrandScanProductChangeOut] = []
    socials_added: list[BrandScanSocialOut] = []
    socials_removed: list[BrandScanSocialOut] = []


class BrandScanOut(BaseModel):
    id: UUID
    site_read_id: UUID
    domain: str
    status: Literal["scanned", "failed"]
    reason: str | None
    pages_scanned: int
    found: BrandScanFoundOut
    previous_scan_id: UUID | None
    changes: BrandScanChangesOut | None = Field(
        description="Null for the brand's first scan: there is nothing to compare with."
    )
    applied: dict[str, Any]
    applied_at: datetime | None
    data_realm: Literal["live", "demo", "test"]
    created_at: datetime
    picture_links: dict[str, str] = Field(
        default={},
        description="Short-lived links (an hour) to our own copies of the logos and photos "
        "found, by their address on the site. A picture not listed is shown from the site.",
    )


def _changes(raw: dict[str, Any] | None) -> BrandScanChangesOut | None:
    if raw is None:
        return None
    flat: dict[str, Any] = {}
    for kind in scans.TEXTS:
        if kind in raw:
            flat[kind] = raw[kind]
    for kind in scans.LISTS:
        entry = raw.get(kind)
        if entry:
            flat[f"{kind}_added"] = entry.get("added", [])
            flat[f"{kind}_removed"] = entry.get("removed", [])
    flat["products_repriced"] = (raw.get("products") or {}).get("changed", [])
    return BrandScanChangesOut.model_validate(flat)


def out(row: BrandScan, picture_links: dict[str, str] | None = None) -> BrandScanOut:
    return BrandScanOut(
        id=row.id,
        site_read_id=row.site_read_id,
        domain=row.domain,
        status=row.status,
        reason=row.reason,
        pages_scanned=row.pages_scanned,
        found=BrandScanFoundOut.model_validate(scans.found_of(row)),
        previous_scan_id=row.previous_scan_id,
        changes=_changes(row.changes),
        applied=dict(row.applied),
        applied_at=row.applied_at,
        data_realm=row.data_realm,
        created_at=row.created_at,
        picture_links=picture_links or {},
    )


async def shown(session: AsyncSession, store: ObjectStore, row: BrandScan) -> BrandScanOut:
    """The scan with links to our copies of its pictures."""
    return out(row, await scan_pictures.links(session, store, row.id))


@router.get("/latest", response_model=BrandScanOut | None)
async def latest_brand_scan(s: Read, maker: Maker, store: Store) -> BrandScanOut | None:
    """The brand's newest scan, or null before its site was first read."""
    async with tenant_session(s.ctx, maker) as session:
        row = await scans.latest(session, s.brand_id)
        return await shown(session, store, row) if row is not None else None


@router.get("", response_model=list[BrandScanOut])
async def list_brand_scans(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=20)] = 5
) -> list[BrandScanOut]:
    async with tenant_session(s.ctx, maker) as session:
        return [out(r) for r in await scans.history(session, s.brand_id, limit)]


@router.get("/{scan_id}", response_model=BrandScanOut)
async def get_brand_scan(scan_id: UUID, s: Read, maker: Maker, store: Store) -> BrandScanOut:
    async with tenant_session(s.ctx, maker) as session:
        return await shown(session, store, await scans.get(session, s.brand_id, scan_id))


class BrandScanKeepIn(BaseModel):
    """What to keep, by the keys the scan shows. Colours, fonts and logos each replace the
    brand's confirmed guideline section of that kind; products are added to the catalog,
    or update the one with the same SKU."""

    model_config = ConfigDict(extra="forbid")
    colors: list[str] = Field(default=[], max_length=20, description="Hex values, #rrggbb.")
    fonts: list[str] = Field(default=[], max_length=10, description="Font families.")
    logos: list[str] = Field(default=[], max_length=10, description="Logo addresses.")
    products: list[str] = Field(default=[], max_length=50, description="Product keys.")
    images: list[str] = Field(
        default=[], max_length=24, description="Photo addresses to copy into the media library."
    )
    pictures_owned: bool = Field(
        default=False,
        description="The business owns these pictures: they get an 'owned' licence. Logos kept "
        "are copied into the media library too.",
    )


class BrandScanKeptOut(BaseModel):
    scan: BrandScanOut
    sections: list[Literal["color_palettes", "typography", "logos"]] = Field(
        description="The guideline sections confirmed from it."
    )
    products_added: int
    products_updated: int
    pictures: int = Field(description="Photos and logos queued to copy into the media library.")


@router.post("/{scan_id}/keep", response_model=BrandScanKeptOut)
async def keep_from_brand_scan(
    scan_id: UUID, body: BrandScanKeepIn, s: Keep, maker: Maker
) -> BrandScanKeptOut:
    """Keeps what a person picked from a scan as brand knowledge, in their name."""
    async with tenant_session(s.ctx, maker) as session:
        org = await session.get(Organization, s.ctx.org_id)
        kept = await scans.keep(
            session,
            s.ctx,
            s.brand_id,
            scan_id,
            scans.Picks(
                body.colors,
                body.fonts,
                body.logos,
                body.products,
                images=body.images,
                pictures_owned=body.pictures_owned,
            ),
            org.default_currency if org is not None else "INR",
        )
        return BrandScanKeptOut(
            scan=out(kept.scan),
            sections=kept.sections,
            products_added=kept.products_added,
            products_updated=kept.products_updated,
            pictures=kept.pictures,
        )
