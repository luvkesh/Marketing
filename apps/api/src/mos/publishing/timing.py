"""The best time to post (``best_time@1``): for each social channel, the hour of day the
brand's own verified posts did best at, for the calendar to suggest when an entry is
planned.

Publishing says which posts count (published, verified by the platform, numbers read from
the account's source, out for at least two days and at most 180; live posts when the
channel has any, otherwise demo ones, never both) and the hour each went out in the
brand's time zone. The statistics and the rule for when the numbers can carry a
suggestion are measurement's (``mos.measurement.post_timing``). Read only: nothing is
stored and nothing is sent.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.integrations.models import IntegrationAccount
from mos.measurement import post_timing
from mos.measurement.post_timing import BestHour, TimedPost
from mos.measurement.posts import latest_numbers
from mos.publishing.models import Publication
from mos.tenancy.models import Brand, Organization

# Channels whose posts are publications with numbers read back (the Phase 5 channels).
CHANNELS = ("instagram", "facebook", "linkedin", "x", "youtube")


async def best_times(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, now: datetime
) -> tuple[str, list[BestHour]]:
    """The brand's time zone and, for each social channel, its suggested hour or why
    there is none."""
    brand = await session.get(Brand, brand_id)
    org = await session.get(Organization, ctx.org_id)
    if brand is None or org is None:
        raise not_found("brand")
    try:
        tz = ZoneInfo(brand.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    today = now.astimezone(tz).date()
    first, _ = post_timing.window(today)
    since = datetime.combine(first, time.min, tz).astimezone(UTC)
    until = now - timedelta(days=post_timing.MIN_AGE_DAYS)
    rows = list(
        await session.execute(
            select(Publication, IntegrationAccount.data_source_id)
            .join(IntegrationAccount, IntegrationAccount.id == Publication.integration_account_id)
            .where(
                Publication.brand_id == brand_id,
                Publication.status == "published",
                Publication.verified_at.is_not(None),
                Publication.external_id.is_not(None),
                Publication.published_at.is_not(None),
                Publication.published_at >= since,
                Publication.channel.in_(CHANNELS),
                IntegrationAccount.data_source_id.is_not(None),
            )
            .order_by(Publication.published_at, Publication.id)
        )
    )
    numbers = await latest_numbers(
        session,
        brand_id,
        [
            (source_id, p.external_id or "")
            for p, source_id in rows
            if source_id is not None and p.published_at is not None and p.published_at <= until
        ],
        today=today,
    )
    by_channel: dict[str, dict[str, list[TimedPost]]] = {c: {} for c in CHANNELS}
    # Posts out for less than MIN_AGE_DAYS are left out, but counted, so the reason can
    # say they are too new rather than that they have no results.
    too_new: dict[tuple[str, str], int] = {}
    for p, source_id in rows:
        if p.published_at is not None and p.published_at > until:
            key = (p.channel, p.data_realm)
            too_new[key] = too_new.get(key, 0) + 1
            continue
        read = numbers.get((source_id, p.external_id or "")) if source_id else None
        value = read.values.get(post_timing.KPI) if read else None
        if (
            read is None
            or value is None
            or value.status != "ok"
            or value.value is None
            or read.data_realm != p.data_realm
            or p.published_at is None
        ):
            # Missing is never zero: a post without the number is left out.
            continue
        by_channel[p.channel].setdefault(p.data_realm, []).append(
            TimedPost(
                p.published_at.astimezone(tz).hour,
                Decimal(value.value),
                value.provisional,
            )
        )
    found: list[BestHour] = []
    for c in CHANNELS:
        # Live and demo posts are never mixed: live posts when the channel has any,
        # otherwise its demo posts (the answer says which, and the app badges demo).
        realms = by_channel[c]
        realm = next(
            (r for r in ("live", "demo") if realms.get(r)),
            next((r for r in ("live", "demo") if too_new.get((c, r))), org.data_realm),
        )
        found.append(
            post_timing.best_hour(
                c, realm, realms.get(realm, []), today=today, too_new=too_new.get((c, realm), 0)
            )
        )
    return brand.timezone, found
