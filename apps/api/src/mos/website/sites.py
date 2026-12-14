"""A brand's sites and their protected zones (backlog 6.1.1).

A site is changed through a connected CMS account (``mode`` cms) or, without one, by a
person (assisted). With a CMS its address is the one the CMS reports, read when the site is
added, so its domain is verified; an assisted site's address is what a person gave, shown as
unverified. Sites are served over HTTPS only. A brand has one active site per domain, and a
CMS account backs one active site.

Zones (``mos.website.zones``) are the defaults, the CMS's own, and those the brand added.
Adding or removing a brand zone is a governance change: it needs ``governance.manage`` and
a recent sign-in (checked by the route), like policies.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import Account, Connector, PageRead, SiteConnector, SiteInfo
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.research.site import normalize_domain
from mos.website import zones
from mos.website.models import Site, SiteZone

MAX_NAME = 120


@dataclass(frozen=True)
class SiteIn:
    name: str
    integration_account_id: UUID | None = None
    base_url: str | None = None


@dataclass(frozen=True)
class Page:
    """A page as the CMS returned it, and the zone that protects it, if any."""

    read: PageRead
    protected_by: zones.Zone | None


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person manages the brand's sites")
    return ctx.user_id


def _https_origin(value: str) -> str:
    """``https://host`` from a URL or a bare domain; anything but HTTPS is refused."""
    text = value.strip()
    if "://" not in text:
        text = f"https://{text}"
    try:
        url = httpx.URL(text)
        host = url.raw_host.decode("ascii").lower().rstrip(".")
    except (httpx.InvalidURL, UnicodeError, ValueError):
        raise ProblemError(422, "invalid_url", "that is not a web address") from None
    if url.scheme != "https":
        raise ProblemError(422, "https_required", "the product changes sites over HTTPS only")
    normalize_domain(host)
    return f"https://{host}"


def _site_connector(row: IntegrationAccount) -> SiteConnector:
    connector = integrations.connector_for(row.platform)
    if connector.profile.website is None:
        raise ProblemError(
            422, "not_a_cms", f"{row.display_name} cannot change a website; connect a CMS"
        )
    return cast("SiteConnector", connector)


async def _site_info(connector: Connector, account: Account) -> SiteInfo:
    return await cast("SiteConnector", connector).site(account)


async def add(session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: SiteIn) -> Site:
    user = _person(ctx)
    name = body.name.strip()
    if not 0 < len(name) <= MAX_NAME:
        raise ProblemError(422, "validation_failed", f"name the site in 1 to {MAX_NAME} letters")
    account: IntegrationAccount | None = None
    if body.integration_account_id is not None:
        account = await session.get(IntegrationAccount, body.integration_account_id)
        if account is None or account.brand_id != brand_id:
            raise not_found("integration account")
        _site_connector(account)
        info = await integrations.read(session, ctx, account, _site_info)
        if not info.base_url.startswith("https://"):
            raise ProblemError(
                422,
                "https_required",
                f"the CMS serves {info.base_url[:200]}; the product changes sites over HTTPS only",
            )
        base_url = _https_origin(info.base_url)
    elif body.base_url:
        base_url = _https_origin(body.base_url)
    else:
        raise ProblemError(
            422, "validation_failed", "connect a CMS account, or give the site's address"
        )
    now = datetime.now(UTC)
    site = Site(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=name,
        base_url=base_url,
        domain=normalize_domain(base_url),
        mode="cms" if account is not None else "assisted",
        integration_account_id=account.id if account is not None else None,
        platform=account.platform if account is not None else None,
        domain_verified_at=now if account is not None else None,
        status="active",
        data_realm=account.data_realm if account is not None else "live",
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(site)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409,
            "site_exists",
            "the brand already has an active site at this domain, or on this CMS account",
        ) from None
    await audit.record(
        session,
        ctx,
        "website.site_added",
        "site",
        site.id,
        {"domain": site.domain, "mode": site.mode, "platform": site.platform},
    )
    return site


async def listed(session: AsyncSession, brand_id: UUID) -> list[Site]:
    rows = await session.scalars(
        select(Site)
        .where(Site.brand_id == brand_id)
        .order_by(Site.status, Site.created_at, Site.id)
    )
    return list(rows)


async def get(session: AsyncSession, brand_id: UUID, site_id: UUID) -> Site:
    site = await session.get(Site, site_id)
    if site is None or site.brand_id != brand_id:
        raise not_found("site")
    return site


async def archive(session: AsyncSession, ctx: OrgContext, site: Site) -> Site:
    user = _person(ctx)
    if site.status == "archived":
        return site
    site.status = "archived"
    site.archived_at = datetime.now(UTC)
    site.archived_by = user
    await session.flush()
    await audit.record(session, ctx, "website.site_archived", "site", site.id, {})
    return site


async def brand_zones(session: AsyncSession, site: Site) -> list[SiteZone]:
    rows = await session.scalars(
        select(SiteZone)
        .where(SiteZone.site_id == site.id, SiteZone.removed_at.is_(None))
        .order_by(SiteZone.created_at, SiteZone.id)
    )
    return list(rows)


def all_zones(site: Site, added: list[SiteZone]) -> tuple[zones.Zone, ...]:
    """Defaults first, then the CMS's own, then the brand's."""
    website = integrations.connector_for(site.platform).profile.website if site.platform else None
    return (
        *zones.DEFAULTS,
        *zones.platform_zones(website),
        *(
            zones.Zone("path" if z.kind == "path" else "resource", z.pattern, z.reason, "brand")
            for z in added
        ),
    )


async def zones_of(session: AsyncSession, site: Site) -> tuple[zones.Zone, ...]:
    return all_zones(site, await brand_zones(session, site))


async def add_zone(
    session: AsyncSession, ctx: OrgContext, site: Site, kind: str, pattern: str, reason: str
) -> SiteZone:
    user = _person(ctx)
    if site.status != "active":
        raise ProblemError(409, "site_archived", "the site is archived")
    stored = zones.check_zone(kind, pattern)
    why = reason.strip()
    if not 0 < len(why) <= zones.MAX_REASON:
        raise ProblemError(
            422, "validation_failed", f"say why in 1 to {zones.MAX_REASON} characters"
        )
    if any(z.kind == kind and z.pattern == stored for z in await zones_of(session, site)):
        raise ProblemError(409, "zone_exists", "this zone already protects the site")
    zone = SiteZone(
        organization_id=ctx.org_id,
        brand_id=site.brand_id,
        site_id=site.id,
        kind=kind,
        pattern=stored,
        reason=why,
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(zone)
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "zone_exists", "this zone already protects the site") from None
    await audit.record(
        session,
        ctx,
        "website.zone_added",
        "site_zone",
        zone.id,
        {"site_id": str(site.id), "kind": kind, "pattern": stored},
    )
    return zone


async def remove_zone(
    session: AsyncSession, ctx: OrgContext, site: Site, zone_id: UUID
) -> SiteZone:
    """Removes a zone the brand added. Default and CMS zones are not stored, so they
    cannot be removed."""
    user = _person(ctx)
    zone = await session.get(SiteZone, zone_id)
    if zone is None or zone.site_id != site.id:
        raise not_found("zone")
    if zone.removed_at is not None:
        return zone
    zone.removed_at = datetime.now(UTC)
    zone.removed_by = user
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.zone_removed",
        "site_zone",
        zone.id,
        {"site_id": str(site.id), "kind": zone.kind, "pattern": zone.pattern},
    )
    return zone


async def check(session: AsyncSession, site: Site, kind: str, path: str) -> zones.Zone | None:
    """The zone that protects a page of this kind at this path, or None. 422 for a path
    that cannot be read safely."""
    return zones.protecting(await zones_of(session, site), kind, zones.normalized(path))


async def pages(session: AsyncSession, ctx: OrgContext, site: Site) -> list[Page]:
    """The site's pages as its CMS lists them, each with the zone that protects it."""
    if site.mode != "cms" or site.integration_account_id is None:
        raise ProblemError(
            409, "assisted_site", "the site has no CMS account; its pages are changed by a person"
        )
    account = await session.get(IntegrationAccount, site.integration_account_id)
    if account is None:
        raise not_found("integration account")

    async def listing(connector: Connector, acct: Account) -> tuple[PageRead, ...]:
        return await cast("SiteConnector", connector).pages(acct)

    found = await integrations.read(session, ctx, account, listing)
    every = await zones_of(session, site)
    return [Page(p, zones.protecting(every, p.kind, p.path)) for p in found]


async def page(session: AsyncSession, ctx: OrgContext, site: Site, ref: str) -> Page:
    """One page as the CMS returns it now (its fields too), with the zone that protects it.
    404 ``page_not_found`` when the CMS has no such page on this site."""
    if site.mode != "cms" or site.integration_account_id is None:
        raise ProblemError(
            409, "assisted_site", "the site has no CMS account; its pages are changed by a person"
        )
    account = await session.get(IntegrationAccount, site.integration_account_id)
    if account is None:
        raise not_found("integration account")

    async def reading(connector: Connector, acct: Account) -> PageRead | None:
        return await cast("SiteConnector", connector).read_page(acct, ref)

    found = await integrations.read(session, ctx, account, reading)
    if found is None:
        raise ProblemError(404, "page_not_found", "the CMS has no such page on this site")
    return Page(found, zones.protecting(await zones_of(session, site), found.kind, found.path))
