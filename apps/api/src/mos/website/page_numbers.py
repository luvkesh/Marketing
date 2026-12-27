"""A site change's page numbers, before and after it went live (backlog 6.3.2).

A site is read page by page by the brand's Search Console and Google Analytics accounts a
data manager links to it (``site.page_account_ids``, at most four; each must read the
site's pages and be in the site's realm). Once a change is live and verified, its page is
added to those accounts' tracked pages and a backfill of the days before is asked for
(``integration.backfill_requested``: the connector worker reads it, as the scheduled sync
reads the days after).

The comparison is two windows of equal length around the day the change went live, that
day left out: the 28 days before and the 28 days after. A window has a value only once
every day of it has been read; the after window has none until it ends. The numbers are
the KPIs of the page from one account at a time. They are put side by side, never
presented as the change's effect.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.pages import AddressError
from mos.connectors.sdk import PageNumbers, PageReader
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.timezones import known_zone
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.measurement import pages as measurement
from mos.measurement.engine import unavailable
from mos.measurement.registry import KpiDefinition
from mos.outbox import service as outbox
from mos.tenancy.models import Brand
from mos.website.models import Site, SiteChange

WINDOW_DAYS = 28
MAX_ACCOUNTS = 4
# Live changes whose pages are tracked when an account is linked.
RECENT_DAYS = 90
# Connectors read at most 92 days in one sync.
MAX_BACKFILL_DAYS = 92
BACKFILL_EVENT = "integration.backfill_requested"
STATEMENT = (
    "Two windows of {n} days, before and after the day the change went live (that day is "
    "left out). A difference is not evidence that the change caused it: seasons, search "
    "rankings, campaigns and other changes move these numbers too."
)
NOT_LIVE = "Numbers are compared once the change is live."
ROLLED_BACK = "The change was rolled back, so the days after it went live do not show it alone."
NO_URL = "The change's public address is not known, so its page cannot be read."
NO_ACCOUNTS = "No Search Console or Analytics account reads this site's pages."


async def brand_zone(session: AsyncSession, site: Site) -> ZoneInfo:
    """The brand's time zone: analytics days are the brand's days, so a change's day, its
    windows and "today" are read in it, never as UTC days."""
    brand = await session.get(Brand, site.brand_id)
    return known_zone(brand.timezone if brand else "UTC")


async def brand_today(session: AsyncSession, site: Site) -> date:
    return datetime.now(await brand_zone(session, site)).date()


def _reader(row: IntegrationAccount) -> tuple[PageReader, PageNumbers] | None:
    try:
        connector = integrations.connector_for(row.platform)
    except ProblemError:
        return None
    profile = connector.profile.page_numbers
    if profile is None:
        return None
    return cast("PageReader", connector), profile


def page_of(row: IntegrationAccount, url: str) -> str | None:
    """``url`` as the account reads it, or None when the account cannot read it."""
    found = _reader(row)
    if found is None:
        return None
    try:
        return found[0].page_address(row.account_ref, url)
    except AddressError:
        return None


def kpis_of(row: IntegrationAccount) -> list[KpiDefinition]:
    """The page KPIs the account gives: none when it reads no pages."""
    found = _reader(row)
    return measurement.kpis_for(found[0].profile.metrics) if found is not None else []


def max_tracked(row: IntegrationAccount) -> int:
    found = _reader(row)
    return found[1].max_tracked if found is not None else 0


def _covers(site: Site, row: IntegrationAccount) -> bool:
    return page_of(row, site.base_url) is not None


async def accounts(session: AsyncSession, site: Site) -> list[IntegrationAccount]:
    """The linked accounts, in the order they were linked; revoked ones are left out."""
    ids = [UUID(i) for i in site.page_account_ids or ()]
    if not ids:
        return []
    rows = {
        r.id: r
        for r in await session.scalars(
            select(IntegrationAccount).where(
                IntegrationAccount.brand_id == site.brand_id,
                IntegrationAccount.id.in_(ids),
                IntegrationAccount.status != "revoked",
            )
        )
    }
    return [rows[i] for i in ids if i in rows]


async def choices(session: AsyncSession, site: Site) -> list[IntegrationAccount]:
    """The brand's accounts that could read the site's pages: page numbers connectors in
    the site's realm, not revoked, whose rule accepts the site's address."""
    return [
        r
        for r in await integrations.list_accounts(session, site.brand_id)
        if r.status != "revoked"
        and r.data_realm == site.data_realm
        and _reader(r) is not None
        and _covers(site, r)
    ]


async def _live_pages(session: AsyncSession, site: Site, today: date) -> list[tuple[str, date]]:
    zone = await brand_zone(session, site)
    since = datetime.combine(today - timedelta(days=RECENT_DAYS), datetime.min.time(), zone)
    rows = await session.scalars(
        select(SiteChange)
        .where(
            SiteChange.brand_id == site.brand_id,
            SiteChange.site_id == site.id,
            SiteChange.status == "published",
            SiteChange.url.is_not(None),
            SiteChange.verified_at >= since,
        )
        .order_by(SiteChange.verified_at.desc(), SiteChange.id)
    )
    return [(str(r.url), r.verified_at.astimezone(zone).date()) for r in rows if r.verified_at]


async def _add_pages(
    session: AsyncSession,
    ctx: OrgContext,
    row: IntegrationAccount,
    pages: list[tuple[str, date]],
    today: date,
) -> list[str]:
    """Adds the pages the account can read to its tracked pages, while it has room, and
    asks for the days before the earliest one to be read. Returns the pages added."""
    found = _reader(row)
    if found is None or row.status == "revoked":
        return []
    reader, profile = found
    current = list(row.tracked_urls or ())
    added: list[tuple[str, date]] = []
    for url, day in pages:
        try:
            page = reader.page_address(row.account_ref, url)
        except AddressError:
            continue
        if page in current:
            continue
        if len(current) >= profile.max_tracked:
            break
        current.append(page)
        added.append((page, day))
    if not added:
        return []
    await integrations.track(session, ctx, row, current)
    end = today - timedelta(days=1)
    start = max(
        min(day for _, day in added) - timedelta(days=WINDOW_DAYS),
        end - timedelta(days=MAX_BACKFILL_DAYS - 1),
    )
    if start <= end:
        await outbox.emit(
            session,
            ctx,
            BACKFILL_EVENT,
            "integration_account",
            row.id,
            {
                "resource": profile.resource,
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
                "pages": [p for p, _ in added],
            },
            brand_id=row.brand_id,
        )
    return [p for p, _ in added]


async def link(
    session: AsyncSession, ctx: OrgContext, site: Site, account_ids: list[UUID]
) -> list[IntegrationAccount]:
    """Sets the accounts that read the site's pages. A newly linked account starts reading
    the pages of the site's changes that went live in the last 90 days, newest first."""
    if site.status != "active":
        raise ProblemError(409, "site_archived", "this site is archived")
    wanted = list(dict.fromkeys(account_ids))
    if len(wanted) > MAX_ACCOUNTS:
        raise ProblemError(
            422, "too_many_accounts", f"at most {MAX_ACCOUNTS} accounts read a site's pages"
        )
    rows: list[IntegrationAccount] = []
    for account_id in wanted:
        row = await integrations.get_account(session, site.brand_id, account_id)
        if row.status == "revoked":
            raise ProblemError(409, "integration_not_connected", "this account is revoked")
        if _reader(row) is None:
            raise ProblemError(422, "no_page_reads", f"{row.platform} reads no single pages")
        if row.data_realm != site.data_realm:
            raise ProblemError(
                422, "realm_mismatch", "demo accounts read demo sites, live accounts live ones"
            )
        if not _covers(site, row):
            raise ProblemError(
                422,
                "account_does_not_cover_site",
                f"{row.display_name} does not read {site.domain}",
            )
        rows.append(row)
    before = {UUID(i) for i in site.page_account_ids or ()}
    ids = [str(r.id) for r in rows]
    if ids == list(site.page_account_ids or ()):
        return rows
    site.page_account_ids = ids
    await session.flush()
    await audit.record(
        session,
        ctx,
        "site.page_accounts_set",
        "site",
        site.id,
        {"accounts": ids, "platforms": [r.platform for r in rows]},
    )
    today = await brand_today(session, site)
    live = await _live_pages(session, site, today)
    for row in rows:
        if row.id not in before and live:
            await _add_pages(session, ctx, row, live, today)
    return rows


async def track_change(
    session: AsyncSession, ctx: OrgContext, site: Site, change: SiteChange
) -> None:
    """Called once a change is live and verified: its page is read by the site's accounts
    from then on, and the days before are asked for."""
    if change.url is None or change.verified_at is None:
        return
    zone = await brand_zone(session, site)
    went_live = change.verified_at.astimezone(zone).date()
    today = datetime.now(zone).date()
    for row in await accounts(session, site):
        await _add_pages(session, ctx, row, [(change.url, went_live)], today)


async def track_page(
    session: AsyncSession, ctx: OrgContext, site: Site, url: str, since: date
) -> None:
    """A live page of the site that no change made (a page test's original, growth EG.3) is
    read by the site's accounts from now on, with the days before ``since`` asked for."""
    today = await brand_today(session, site)
    for row in await accounts(session, site):
        await _add_pages(session, ctx, row, [(url, since)], today)


@dataclass(frozen=True)
class AccountNumbers:
    account: IntegrationAccount
    # The page as this account reads it, when it does.
    page: str | None
    kpis: list[KpiDefinition]
    before: list[measurement.WindowValue]
    after: list[measurement.WindowValue]
    reason: str | None


@dataclass(frozen=True)
class ChangeNumbers:
    change: SiteChange
    window_days: int
    went_live_on: date | None
    before: tuple[date, date] | None
    after: tuple[date, date] | None
    statement: str
    accounts: list[AccountNumbers]
    reason: str | None


def _unavailable(
    kpis: list[KpiDefinition], reason: str, window: tuple[date, date], days_read: int = 0
) -> list[measurement.WindowValue]:
    out = []
    for kpi in kpis:
        value = unavailable(kpi, reason, [], {})
        value.period = window
        out.append(measurement.WindowValue(value, days_read))
    return out


def _why_not(row: IntegrationAccount, page: str | None, limit: int) -> str | None:
    if page is None:
        return "This account does not read this page."
    if page not in (row.tracked_urls or ()):
        return f"This account does not read this page (it reads at most {limit} pages)."
    if row.data_source_id is None:
        return "Not read yet."
    return None


async def numbers(
    session: AsyncSession, site: Site, change: SiteChange, today: date
) -> ChangeNumbers:
    statement = STATEMENT.format(n=WINDOW_DAYS)

    def empty(reason: str) -> ChangeNumbers:
        return ChangeNumbers(change, WINDOW_DAYS, None, None, None, statement, [], reason)

    if change.verified_at is None or change.status not in ("published", "rolled_back"):
        return empty(NOT_LIVE)
    if change.status == "rolled_back":
        return empty(ROLLED_BACK)
    if change.url is None:
        return empty(NO_URL)
    # The day it went live in the brand's zone (02:30 IST on 25 Dec is 25 Dec, not 24 Dec):
    # the analytics days the windows hold are the brand's days.
    day = change.verified_at.astimezone(await brand_zone(session, site)).date()
    before = (day - timedelta(days=WINDOW_DAYS), day - timedelta(days=1))
    after = (day + timedelta(days=1), day + timedelta(days=WINDOW_DAYS))
    found: list[AccountNumbers] = []
    for row in await accounts(session, site):
        reader = _reader(row)
        if reader is None:
            continue
        kpis = measurement.kpis_for(reader[0].profile.metrics)
        page = page_of(row, change.url)

        source_id = row.data_source_id
        reason = _why_not(row, page, reader[1].max_tracked)
        if reason is not None or page is None or source_id is None:
            reason = reason or "Not read yet."
            found.append(
                AccountNumbers(
                    row,
                    page,
                    kpis,
                    _unavailable(kpis, reason, before),
                    _unavailable(kpis, reason, after),
                    reason,
                )
            )
            continue
        windows = await measurement.page_windows(
            session,
            site.brand_id,
            data_source_id=source_id,
            url=page,
            kpis=kpis,
            windows=[before, after],
            today=today,
        )
        after_values = windows[1]
        if today <= after[1]:
            last = f"{after[1].day} {after[1]:%b %Y}"
            ends = f"The {WINDOW_DAYS} days after it went live end on {last}."
            read = min((w.days_read for w in after_values), default=0)
            after_values = _unavailable(kpis, ends, after, read)
        found.append(AccountNumbers(row, page, kpis, windows[0], after_values, None))
    return ChangeNumbers(
        change,
        WINDOW_DAYS,
        day,
        before,
        after,
        statement,
        found,
        None if found else NO_ACCOUNTS,
    )
