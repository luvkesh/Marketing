"""Lead Hunter's funnel, day by day, in the brand's time zone (backlog L.4.1): what
``mos.measurement.lead_readings`` records for Results and The Daily Grow.

Counted from the lead tables as they stand, so a lead that is no longer won, or a call that
was cancelled, drops out of the day it was counted for at the next round:

- leads found: ``lead.first_seen_at``;
- calls booked: ``lead_booking.created_at`` of calls still booked;
- leads won: ``lead.staged_at`` of leads whose stage is ``won``.

Each is per the lead's channel and the post that first brought them.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Select, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from mos.leads.booking_models import LeadBooking
from mos.leads.hunter_models import Lead
from mos.measurement.lead_readings import BOOKED, HUNTED, WON, Count


def _day(col: InstrumentedAttribute[datetime], zone: str) -> ColumnElement[date]:
    return cast(func.timezone(zone, col), Date)


async def funnel_days(
    session: AsyncSession,
    brand_id: UUID,
    first: date,
    last: date,
    zone: str,
    realm: Literal["live", "demo"],
) -> dict[date, list[Count]]:
    """The brand's counts for ``first``..``last`` (the brand's days), by day. A day with
    nothing is left out."""
    tz = ZoneInfo(zone)
    start = datetime.combine(first, time(), tz)
    end = datetime.combine(last + timedelta(days=1), time(), tz)

    found_day = _day(Lead.first_seen_at, zone)
    won_day = _day(Lead.staged_at, zone)
    booked_day = _day(LeadBooking.created_at, zone)
    queries: Sequence[tuple[str, Select[date, str, UUID | None, int]]] = (
        (
            HUNTED,
            select(found_day, Lead.channel, Lead.first_publication_id, func.count())
            .where(
                Lead.brand_id == brand_id,
                Lead.data_realm == realm,
                Lead.first_seen_at >= start,
                Lead.first_seen_at < end,
            )
            .group_by(found_day, Lead.channel, Lead.first_publication_id),
        ),
        (
            WON,
            select(won_day, Lead.channel, Lead.first_publication_id, func.count())
            .where(
                Lead.brand_id == brand_id,
                Lead.data_realm == realm,
                Lead.stage == "won",
                Lead.staged_at >= start,
                Lead.staged_at < end,
            )
            .group_by(won_day, Lead.channel, Lead.first_publication_id),
        ),
        (
            BOOKED,
            select(booked_day, Lead.channel, Lead.first_publication_id, func.count())
            .join(Lead, Lead.id == LeadBooking.lead_id)
            .where(
                LeadBooking.brand_id == brand_id,
                LeadBooking.data_realm == realm,
                LeadBooking.status == "booked",
                LeadBooking.created_at >= start,
                LeadBooking.created_at < end,
            )
            .group_by(booked_day, Lead.channel, Lead.first_publication_id),
        ),
    )
    out: dict[date, list[Count]] = defaultdict(list)
    for metric, query in queries:
        for day, channel, post_id, n in (await session.execute(query)).all():
            out[day].append(Count(metric, channel, post_id, int(n)))
    return dict(out)


async def funnel_brands(session: AsyncSession) -> list[tuple[UUID, str]]:
    """The (brand, realm) pairs that have a lead: each is read every round, so a brand whose
    counts all fell away still gets its readings withdrawn."""
    rows = await session.execute(select(Lead.brand_id, Lead.data_realm).distinct())
    return sorted(((b, r) for b, r in rows), key=lambda p: (str(p[0]), p[1]))
