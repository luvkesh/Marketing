"""The brand's websites and their protected zones (backlog 6.1.1).

Reading needs ``brand.read``. Adding or archiving a site needs ``integrations.manage`` (it
ties a CMS account to the brand's site). Adding or removing a protected zone needs
``governance.manage`` and a recent second factor, as a policy change does; the default
zones and the CMS's own cannot be removed. Listing a site's pages reads them from its CMS,
which changes nothing there, so it is not an Action Gateway action.
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.connectors.sdk import Website
from mos.core.db import tenant_session
from mos.integrations import service as integrations
from mos.website import sites, zones
from mos.website.models import Site, SiteZone

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["website"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("integrations.manage"))]
Govern = Annotated[BrandScope, Depends(brand_scope("governance.manage"))]
ZoneKind = Literal["path", "resource"]


class ZoneOut(BaseModel):
    id: UUID | None = Field(description="Set for zones the brand added; they can be removed.")
    kind: ZoneKind
    pattern: str = Field(description="A path pattern (path) or a kind of resource (resource).")
    reason: str
    source: Literal["default", "platform", "brand"]
    created_at: datetime | None


class CmsOut(BaseModel):
    """What the site's CMS lets the product change."""

    name: str
    kinds: list[str] = Field(description="Kinds of page the product may write.")
    paths: dict[str, str] = Field(description="The address a new page of each kind gets.")
    staging: str
    revisions: bool
    verified_by: str


class SiteOut(BaseModel):
    id: UUID
    name: str
    base_url: str
    domain: str
    mode: Literal["cms", "assisted"] = Field(
        description="cms: changed through the connected CMS account. assisted: a person "
        "makes changes."
    )
    integration_account_id: UUID | None
    platform: str | None
    domain_verified_at: datetime | None = Field(
        description="When the CMS reported this address; null for an assisted site."
    )
    status: Literal["active", "archived"]
    data_realm: str
    cms: CmsOut | None
    zones: list[ZoneOut] = Field(description="Defaults first, then the CMS's, then the brand's.")
    created_at: datetime
    archived_at: datetime | None


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=sites.MAX_NAME)
    integration_account_id: UUID | None = Field(
        default=None, description="A connected CMS account; its site's address is read from it."
    )
    base_url: str | None = Field(
        default=None,
        max_length=300,
        description="For a site without a CMS account (assisted): its HTTPS address.",
    )


class ZoneIn(BaseModel):
    kind: ZoneKind
    pattern: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=zones.MAX_REASON)


class ProtectionOut(BaseModel):
    path: str
    kind: str
    protected: bool
    zone: ZoneOut | None


class PageOut(BaseModel):
    ref: str
    kind: str
    path: str
    status: Literal["live", "draft"]
    version: str
    title: str
    url: str | None
    protected: bool
    zone: ZoneOut | None


def _cms(website: Website | None) -> CmsOut | None:
    if website is None:
        return None
    return CmsOut(
        name=website.name,
        kinds=list(website.kinds),
        paths=dict(website.paths),
        staging=website.staging,
        revisions=website.revisions,
        verified_by=website.verified_by,
    )


def _zone(zone: zones.Zone, row: SiteZone | None = None) -> ZoneOut:
    return ZoneOut(
        id=row.id if row is not None else None,
        kind=zone.kind,
        pattern=zone.pattern,
        reason=zone.reason,
        source=zone.source,
        created_at=row.created_at if row is not None else None,
    )


def _zones_out(site: Site, added: list[SiteZone]) -> list[ZoneOut]:
    every = sites.all_zones(site, added)
    rows = {(z.kind, z.pattern): z for z in added}
    return [_zone(z, rows.get((z.kind, z.pattern)) if z.source == "brand" else None) for z in every]


def _site_out(site: Site, added: list[SiteZone]) -> SiteOut:
    website = integrations.connector_for(site.platform).profile.website if site.platform else None
    return SiteOut(
        id=site.id,
        name=site.name,
        base_url=site.base_url,
        domain=site.domain,
        mode="cms" if site.mode == "cms" else "assisted",
        integration_account_id=site.integration_account_id,
        platform=site.platform,
        domain_verified_at=site.domain_verified_at,
        status="active" if site.status == "active" else "archived",
        data_realm=site.data_realm,
        cms=_cms(website),
        zones=_zones_out(site, added),
        created_at=site.created_at,
        archived_at=site.archived_at,
    )


@router.get("/brands/{brand_id}/sites", response_model=list[SiteOut])
async def list_sites(s: Read, maker: Maker) -> Any:
    """Active sites first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            _site_out(site, await sites.brand_zones(session, site))
            for site in await sites.listed(session, s.brand_id)
        ]


@router.post("/brands/{brand_id}/sites", response_model=SiteOut, status_code=201)
async def add_site(body: SiteIn, s: Manage, maker: Maker) -> Any:
    """With a CMS account, the site's address is the one the CMS reports (verified);
    without one, the address given (assisted, unverified). HTTPS only."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.add(
            session,
            s.ctx,
            s.brand_id,
            sites.SiteIn(body.name, body.integration_account_id, body.base_url),
        )
        return _site_out(site, [])


@router.get("/brands/{brand_id}/sites/{site_id}", response_model=SiteOut)
async def get_site(site_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _site_out(site, await sites.brand_zones(session, site))


@router.post("/brands/{brand_id}/sites/{site_id}/archive", response_model=SiteOut)
async def archive_site(site_id: UUID, s: Manage, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.archive(session, s.ctx, await sites.get(session, s.brand_id, site_id))
        return _site_out(site, await sites.brand_zones(session, site))


@router.post("/brands/{brand_id}/sites/{site_id}/zones", response_model=ZoneOut, status_code=201)
async def add_zone(
    site_id: UUID, body: ZoneIn, s: Govern, maker: Maker, sign_in: RecentSignIn
) -> Any:
    """Protects more of the site. Needs a recent second factor (checked once the zone is
    otherwise valid; refusing rolls it back)."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await sites.add_zone(session, s.ctx, site, body.kind, body.pattern, body.reason)
        sign_in.require("website.zone_add")
        return _zone(zones.Zone(body.kind, row.pattern, row.reason, "brand"), row)


@router.delete("/brands/{brand_id}/sites/{site_id}/zones/{zone_id}", status_code=204)
async def remove_zone(
    site_id: UUID, zone_id: UUID, s: Govern, maker: Maker, sign_in: RecentSignIn
) -> Response:
    """Removes a zone the brand added; default and CMS zones cannot be removed. Needs a
    recent second factor."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        await sites.remove_zone(session, s.ctx, site, zone_id)
        sign_in.require("website.zone_remove")
    return Response(status_code=204)


@router.get("/brands/{brand_id}/sites/{site_id}/protection", response_model=ProtectionOut)
async def check_protection(
    site_id: UUID,
    s: Read,
    maker: Maker,
    path: Annotated[str, Query(min_length=1, max_length=2000)],
    kind: Annotated[str, Query(min_length=1, max_length=40)] = "page",
) -> Any:
    """Whether the product may change a page of this kind at this path, and if not, the
    zone that protects it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        zone = await sites.check(session, site, kind, path)
        return ProtectionOut(
            path=zones.normalized(path),
            kind=kind.strip().lower(),
            protected=zone is not None,
            zone=_zone(zone) if zone is not None else None,
        )


@router.get("/brands/{brand_id}/sites/{site_id}/pages", response_model=list[PageOut])
async def list_pages(site_id: UUID, s: Read, maker: Maker) -> Any:
    """The site's pages as its CMS lists them now, each marked if a zone protects it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        found = await sites.pages(session, s.ctx, site)
        return [
            PageOut(
                ref=p.read.ref,
                kind=p.read.kind,
                path=p.read.path,
                status=p.read.status,
                version=p.read.version,
                title=p.read.fields.get("title", ""),
                url=p.read.url,
                protected=p.protected_by is not None,
                zone=_zone(p.protected_by) if p.protected_by is not None else None,
            )
            for p in found
        ]
