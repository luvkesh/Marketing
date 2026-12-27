"""A site's Core Web Vitals (backlog 6.3.1).

A site's speed is read by a Core Web Vitals account (a connector whose profile has
``web_vitals``) for the site's domain: each day it reads field numbers for the origin and
the pages it tracks, and a person may ask for a lab run of any page on the origin. The
numbers live in measurement; this module ties them to the site. Connecting the account is
an ``integration.connect`` through the Action Gateway, like any other account.
"""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import FormFactor, WebVitals
from mos.connectors.web_vitals import kind_of, origin_of
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import Outcome, TokenConfig
from mos.measurement import service as measurement
from mos.measurement import web_vitals as numbers
from mos.measurement.models import DataSource
from mos.website.models import Site


@dataclass(frozen=True)
class SiteVitals:
    site: Site
    origin: str
    account: IntegrationAccount | None
    profile: WebVitals | None
    source: DataSource | None
    addresses: list[numbers.AddressVitals]
    # Why there are no numbers, when there are none.
    reason: str | None


def _profile(platform: str) -> WebVitals | None:
    try:
        return integrations.connector_for(platform).profile.web_vitals
    except ProblemError:
        return None


def _active(site: Site) -> None:
    if site.status != "active":
        raise ProblemError(409, "site_archived", "the site is archived")


async def account_of(session: AsyncSession, site: Site) -> IntegrationAccount | None:
    """The site's Core Web Vitals account: one for its domain, a connected one first."""
    rows = await session.scalars(
        select(IntegrationAccount)
        .where(
            IntegrationAccount.brand_id == site.brand_id,
            IntegrationAccount.account_ref == site.domain,
            IntegrationAccount.status != "revoked",
        )
        .order_by(IntegrationAccount.created_at, IntegrationAccount.id)
    )
    found = [r for r in rows if _profile(r.platform) is not None]
    connected = [r for r in found if r.status == "connected"]
    if connected:
        return connected[0]
    return found[0] if found else None


async def read(session: AsyncSession, site: Site, today: date) -> SiteVitals:
    origin = origin_of(site.domain)
    account = await account_of(session, site)
    if account is None:
        return SiteVitals(
            site, origin, None, None, None, [], "No Core Web Vitals account reads this site."
        )
    profile = _profile(account.platform)
    source = (
        await session.get(DataSource, account.data_source_id) if account.data_source_id else None
    )
    targets = [origin, *(u for u in account.tracked_urls or () if u != origin)]
    addresses = [(url, kind_of(origin, url)) for url in targets]
    found = (
        await numbers.site_vitals(
            session, site.brand_id, data_source_id=source.id, addresses=addresses, today=today
        )
        if source is not None
        else []
    )
    reason = None
    if source is None:
        reason = "This account stores no numbers."
    elif source.last_synced_at is None:
        reason = "Not read yet: field numbers are read once a day."
    return SiteVitals(site, origin, account, profile, source, found, reason)


async def connect(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    site: Site,
    *,
    platform: str,
    idempotency_key: str | None = None,
) -> Outcome:
    """Connect a Core Web Vitals account for the site's domain (``integration.connect``)."""
    _active(site)
    if _profile(platform) is None:
        raise ProblemError(422, "not_web_vitals", f"{platform} does not read Core Web Vitals")
    # Demo numbers never describe a live site (and live ones never a demo site): the page
    # would show them as its real visitors, and the SEO strategist reads them as evidence.
    realm = "demo" if integrations.connector_for(platform).profile.simulated else "live"
    if realm != site.data_realm:
        raise ProblemError(
            422, "realm_mismatch", "demo accounts read demo sites, live accounts live ones"
        )
    return await integrations.connect(
        session,
        ctx,
        store,
        tokens,
        site.brand_id,
        platform=platform,
        account_ref=site.domain,
        display_name=f"Core Web Vitals for {site.domain}",
        idempotency_key=idempotency_key,
    )


async def _account(session: AsyncSession, site: Site) -> IntegrationAccount:
    _active(site)
    account = await account_of(session, site)
    if account is None:
        raise ProblemError(
            409, "no_web_vitals_account", "connect a Core Web Vitals account for this site first"
        )
    return account


async def track(session: AsyncSession, ctx: OrgContext, site: Site, urls: list[str]) -> None:
    """Set the pages read each day beside the origin."""
    await integrations.track(session, ctx, await _account(session, site), urls)


async def lab_run(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    site: Site,
    *,
    url: str,
    form_factor: FormFactor,
    limiter: RateLimiter | None = None,
) -> UUID:
    """Run the lab on one page of the site; returns the stored run's id."""
    account = await _account(session, site)
    ingest: measurement.SyncIngest = await integrations.lab_run(
        session, ctx, store, account, url=url, form_factor=form_factor, limiter=limiter
    )
    return ingest.run.id
