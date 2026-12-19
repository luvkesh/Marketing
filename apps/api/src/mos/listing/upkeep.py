"""What the brand's Google listing needs next (backlog L.2), worked out in code
(``listing_upkeep@1``), never by a model.

For each connected account that keeps a business listing, from the changes this app sent
and saw confirmed (``listing_update``) and the brand's season planner:
- ``nothing_posted``: no offer is running and nothing was posted in the last 7 days;
- ``offer_ending``: a running offer ends within 2 days;
- ``special_day``: a festival or a holiday of the season planner starts within 14 days and
  no hours were asked for any of its days;
- ``no_new_photo``: no photo was added in the last 30 days.
The app does not read the listing back from Google yet, so a change made in Google's own
app is not seen here; the page says so.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.listing.models import ListingUpdate
from mos.listing.service import POST
from mos.seasons.models import SeasonEvent
from mos.tenancy.models import Brand

RULE: Final = "listing_upkeep@1"
POST_EVERY_DAYS: Final = 7
OFFER_ENDING_DAYS: Final = 2
SPECIAL_DAY_AHEAD_DAYS: Final = 14
PHOTO_EVERY_DAYS: Final = 30
SPECIAL_KINDS: Final = ("festival", "holiday")


@dataclass(frozen=True)
class Check:
    key: str
    # The kind of change that settles it (offer, special_hours, photo).
    fix: str
    # Facts for the words the page writes: a day, a name, how many days.
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Upkeep:
    account: IntegrationAccount
    # The newest confirmed change of each kind, and the offers still running.
    running_offers: list[ListingUpdate]
    last_post: ListingUpdate | None
    hours: ListingUpdate | None
    special_days: list[ListingUpdate]
    last_photo: ListingUpdate | None
    in_progress: int
    checks: list[Check]


def _zone(brand: Brand | None) -> ZoneInfo:
    try:
        return ZoneInfo(brand.timezone if brand else "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def _day(at: datetime | None, zone: ZoneInfo) -> date | None:
    return None if at is None else at.astimezone(zone).date()


def _newest(rows: list[ListingUpdate], *kinds: str) -> ListingUpdate | None:
    return next((r for r in rows if r.kind in kinds), None)


def checks_for(
    live: list[ListingUpdate],
    asked_special: list[ListingUpdate],
    events: list[SeasonEvent],
    today: date,
    zone: ZoneInfo,
) -> list[Check]:
    """``live`` newest first; ``asked_special`` every special day asked for and not failed."""
    out: list[Check] = []
    running = [
        r for r in live if r.kind == "offer" and r.ends_on is not None and r.ends_on >= today
    ]
    last_post = _newest(live, "offer", "update")
    posted_on = _day(last_post.verified_at, zone) if last_post is not None else None
    if not running and (posted_on is None or (today - posted_on).days >= POST_EVERY_DAYS):
        facts = {} if posted_on is None else {"days_since": (today - posted_on).days}
        out.append(Check("nothing_posted", "offer", facts))
    for offer in running:
        assert offer.ends_on is not None  # noqa: S101 (filtered above)
        if (offer.ends_on - today).days <= OFFER_ENDING_DAYS:
            out.append(
                Check(
                    "offer_ending",
                    "offer",
                    {
                        "title": str(offer.content.get("title", "")),
                        "ends_on": offer.ends_on.isoformat(),
                    },
                )
            )
    covered = {r.starts_on for r in asked_special}
    for event in events:
        days = {
            event.starts_on + timedelta(days=n)
            for n in range((event.ends_on - event.starts_on).days + 1)
        }
        if not days & covered:
            out.append(
                Check(
                    "special_day",
                    "special_hours",
                    {
                        "name": event.name,
                        "day": max(event.starts_on, today).isoformat(),
                        "season_event_id": str(event.id),
                    },
                )
            )
    last_photo = _newest(live, "photo")
    photo_on = _day(last_photo.verified_at, zone) if last_photo is not None else None
    if photo_on is None or (today - photo_on).days >= PHOTO_EVERY_DAYS:
        facts = {} if photo_on is None else {"days_since": (today - photo_on).days}
        out.append(Check("no_new_photo", "photo", facts))
    return out


async def upkeep(
    session: AsyncSession, brand_id: UUID, *, today: date | None = None
) -> list[Upkeep]:
    brand = await session.get(Brand, brand_id)
    zone = _zone(brand)
    on = today or datetime.now(zone).date()
    accounts = [
        a
        for a in await integrations.list_accounts(session, brand_id)
        if a.status == "connected"
        and POST in integrations.connector_for(a.platform).profile.actions
    ]
    if not accounts:
        return []
    events = list(
        await session.scalars(
            select(SeasonEvent)
            .where(
                SeasonEvent.brand_id == brand_id,
                SeasonEvent.status == "active",
                SeasonEvent.kind.in_(SPECIAL_KINDS),
                SeasonEvent.ends_on >= on,
                SeasonEvent.starts_on <= on + timedelta(days=SPECIAL_DAY_AHEAD_DAYS),
            )
            .order_by(SeasonEvent.starts_on, SeasonEvent.name)
        )
    )
    rows = list(
        await session.scalars(
            select(ListingUpdate)
            .where(
                ListingUpdate.brand_id == brand_id,
                ListingUpdate.integration_account_id.in_([a.id for a in accounts]),
                ListingUpdate.status != "failed",
            )
            .order_by(ListingUpdate.created_at.desc(), ListingUpdate.id.desc())
        )
    )
    out = []
    for account in accounts:
        mine = [r for r in rows if r.integration_account_id == account.id]
        live = [r for r in mine if r.status == "live"]
        special = [r for r in mine if r.kind == "special_hours"]
        out.append(
            Upkeep(
                account=account,
                running_offers=[
                    r
                    for r in live
                    if r.kind == "offer" and r.ends_on is not None and r.ends_on >= on
                ],
                last_post=_newest(live, "offer", "update"),
                hours=_newest(live, "hours"),
                special_days=sorted(
                    (
                        r
                        for r in live
                        if r.kind == "special_hours"
                        and r.starts_on is not None
                        and r.starts_on >= on
                    ),
                    key=lambda r: (r.starts_on, r.id),
                ),
                last_photo=_newest(live, "photo"),
                in_progress=sum(1 for r in mine if r.status != "live"),
                checks=checks_for(live, special, events, on, zone),
            )
        )
    return out
