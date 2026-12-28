"""Lead Hunter part 3: when a brand takes calls, the free times a lead can pick, and the
calls booked (backlog L.3.1).

Free times are worked out in code from the brand's hours in its own time zone (days with a
change of clock included), minus calls already booked and the gap kept after each. A time
is free only while it is still in that list when the lead presses it: the unique index on
booked start times settles two presses of the same time. Nothing here reaches outside the
app; putting the call on Google Calendar goes through the Action Gateway later (L.3.2).
"""

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts import service as alerts
from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.leads import hunter
from mos.leads.booking_models import (
    CALL_MINUTES,
    GAP_MINUTES,
    MAX_BOOKING_NOTE,
    MAX_DAYS_AHEAD,
    MAX_EMAIL,
    MAX_NAME,
    MAX_NOTICE_HOURS,
    MAX_PHONE,
    MAX_TITLE,
    MAX_WHERE,
    BookingSetting,
    LeadBooking,
)
from mos.leads.hunter_models import MAX_NOTE, Lead
from mos.paylinks import tokens
from mos.tenancy.models import Brand

RULE: Final = "booking-times@1"
WEEKDAYS: Final = tuple(str(d) for d in range(1, 8))
MAX_SPANS: Final = 4
MAX_SLOTS: Final = 600
_CLOCK: Final = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_EMAIL: Final = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_PHONE: Final = re.compile(r"^\+?[0-9 ()-]{6,20}$")
# Monday to Friday, 10:00 to 18:00: a starting point the brand changes.
DEFAULT_HOURS: Final[dict[str, list[list[str]]]] = {
    d: ([["10:00", "18:00"]] if int(d) <= 5 else []) for d in WEEKDAYS
}


@dataclass(frozen=True)
class Times:
    """What a brand takes calls for, as saved or the starting point when nothing is."""

    taking: bool
    title: str
    where: str
    call_minutes: int
    gap_minutes: int
    days_ahead: int
    notice_hours: int
    hours: dict[str, list[list[str]]]
    saved: bool


def _default(brand: Brand) -> Times:
    return Times(
        taking=False,
        title=f"A call with {brand.name}"[:MAX_TITLE],
        where="We call you on the number you leave.",
        call_minutes=30,
        gap_minutes=15,
        days_ahead=14,
        notice_hours=4,
        hours={d: [list(s) for s in v] for d, v in DEFAULT_HOURS.items()},
        saved=False,
    )


def _times(row: BookingSetting) -> Times:
    return Times(
        taking=row.taking,
        title=row.title,
        where=row.where,
        call_minutes=row.call_minutes,
        gap_minutes=row.gap_minutes,
        days_ahead=row.days_ahead,
        notice_hours=row.notice_hours,
        hours={d: [list(s) for s in row.hours.get(d, [])] for d in WEEKDAYS},
        saved=True,
    )


def zone_of(brand: Brand) -> ZoneInfo:
    try:
        return ZoneInfo(brand.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(
            422, "invalid_timezone", f"the brand's time zone {brand.timezone!r} is not known"
        ) from None


async def _brand(session: AsyncSession, brand_id: UUID) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


async def times_of(session: AsyncSession, brand_id: UUID) -> tuple[Brand, Times]:
    brand = await _brand(session, brand_id)
    row = await session.get(BookingSetting, brand_id)
    return brand, (_times(row) if row is not None else _default(brand))


def _minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def check_hours(hours: Mapping[str, Any]) -> dict[str, list[list[str]]]:
    """Hours as saved: every weekday, spans in order that do not overlap, on whole
    5 minutes. 422 ``invalid_hours`` otherwise."""

    def bad(why: str) -> ProblemError:
        return ProblemError(422, "invalid_hours", why)

    unknown = set(hours) - set(WEEKDAYS)
    if unknown:
        raise bad(f"days are 1 (Monday) to 7 (Sunday), not {sorted(unknown)}")
    out: dict[str, list[list[str]]] = {}
    for day in WEEKDAYS:
        spans = hours.get(day) or []
        if not isinstance(spans, list) or len(spans) > MAX_SPANS:
            raise bad(f"at most {MAX_SPANS} spans a day")
        kept: list[list[str]] = []
        for span in spans:
            if (
                not isinstance(span, list | tuple)
                or len(span) != 2
                or not all(isinstance(c, str) and _CLOCK.match(c) for c in span)
            ):
                raise bad("each span is two times like 09:30")
            start, end = _minutes(span[0]), _minutes(span[1])
            if start % 5 or end % 5:
                raise bad("times are on whole 5 minutes")
            if end <= start:
                raise bad(f"{span[0]} to {span[1]}: the end comes after the start")
            kept.append([span[0], span[1]])
        kept.sort(key=lambda s: s[0])
        for before, after in itertools.pairwise(kept):
            if _minutes(after[0]) < _minutes(before[1]):
                raise bad(f"{before[0]} to {before[1]} and {after[0]} to {after[1]} overlap")
        out[day] = kept
    return out


async def save_times(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, changes: Mapping[str, Any]
) -> Times:
    """Saves what was sent over what is kept (or the starting point). Audit
    ``booking_setting.saved``."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "only a person sets booking hours")
    brand, now_times = await times_of(session, brand_id)
    merged: dict[str, Any] = {
        "taking": now_times.taking,
        "title": now_times.title,
        "where": now_times.where,
        "call_minutes": now_times.call_minutes,
        "gap_minutes": now_times.gap_minutes,
        "days_ahead": now_times.days_ahead,
        "notice_hours": now_times.notice_hours,
        "hours": now_times.hours,
    }
    merged.update({k: v for k, v in changes.items() if v is not None})
    title = str(merged["title"]).strip()
    where = str(merged["where"]).strip()
    if not title or len(title) > MAX_TITLE:
        raise ProblemError(422, "invalid_title", f"a title of 1 to {MAX_TITLE} characters")
    if not where or len(where) > MAX_WHERE:
        raise ProblemError(422, "invalid_where", f"say how the call happens in {MAX_WHERE}")
    if merged["call_minutes"] not in CALL_MINUTES:
        raise ProblemError(422, "invalid_call_minutes", f"a call is one of {CALL_MINUTES}")
    if merged["gap_minutes"] not in GAP_MINUTES:
        raise ProblemError(422, "invalid_gap_minutes", f"the gap is one of {GAP_MINUTES}")
    if not 1 <= int(merged["days_ahead"]) <= MAX_DAYS_AHEAD:
        raise ProblemError(422, "invalid_days_ahead", f"1 to {MAX_DAYS_AHEAD} days ahead")
    if not 0 <= int(merged["notice_hours"]) <= MAX_NOTICE_HOURS:
        raise ProblemError(422, "invalid_notice_hours", f"0 to {MAX_NOTICE_HOURS} hours")
    hours = check_hours(merged["hours"])
    if merged["taking"] and not any(hours.values()):
        raise ProblemError(422, "no_hours", "add the hours you take calls before turning it on")
    row = await session.get(BookingSetting, brand_id)
    if row is None:
        row = BookingSetting(organization_id=brand.organization_id, brand_id=brand_id)
        session.add(row)
    row.taking = bool(merged["taking"])
    row.title, row.where = title, where
    row.call_minutes, row.gap_minutes = int(merged["call_minutes"]), int(merged["gap_minutes"])
    row.days_ahead, row.notice_hours = int(merged["days_ahead"]), int(merged["notice_hours"])
    row.hours = hours
    row.updated_by = ctx.user_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "booking_setting.saved",
        "brand",
        brand_id,
        {"taking": row.taking, "call_minutes": row.call_minutes, "days_ahead": row.days_ahead},
    )
    return _times(row)


def _same_clock(at_utc: datetime, local: datetime, zone: ZoneInfo) -> bool:
    """Whether a local time exists as written (a change of clock skips some)."""
    back = at_utc.astimezone(zone)
    return (back.date(), back.time()) == (local.date(), local.time())


def free_times(
    times: Times,
    zone: ZoneInfo,
    booked: Sequence[tuple[datetime, datetime]],
    now: datetime,
) -> list[datetime]:
    """The start times a lead can pick, soonest first, as aware UTC times.

    Each span is stepped by call length plus gap from its start; a call must end inside its
    span, start after the notice, and keep the gap clear of every booked call. A local time
    that a change of clock skips or repeats is counted once, by its UTC time."""
    length = timedelta(minutes=times.call_minutes)
    gap = timedelta(minutes=times.gap_minutes)
    earliest = now + timedelta(hours=times.notice_hours)
    first_day = now.astimezone(zone).date()
    out: dict[datetime, None] = {}
    for offset in range(times.days_ahead + 1):
        day: date = first_day + timedelta(days=offset)
        for start_clock, end_clock in times.hours.get(str(day.isoweekday()), []):
            at = datetime.combine(day, time.fromisoformat(start_clock), zone)
            end = datetime.combine(day, time.fromisoformat(end_clock), zone)
            while at + length <= end:
                start_utc = at.astimezone(UTC)
                stop_utc = start_utc + length
                clear = all(
                    stop_utc + gap <= b_start or start_utc >= b_end + gap
                    for b_start, b_end in booked
                )
                if start_utc >= earliest and clear and _same_clock(start_utc, at, zone):
                    out[start_utc] = None
                    if len(out) >= MAX_SLOTS:
                        return sorted(out)
                at += length + gap
    return sorted(out)


async def _booked(
    session: AsyncSession, brand_id: UUID, after: datetime
) -> list[tuple[datetime, datetime]]:
    rows = await session.execute(
        select(LeadBooking.starts_at, LeadBooking.ends_at).where(
            LeadBooking.brand_id == brand_id,
            LeadBooking.status == "booked",
            LeadBooking.ends_at > after - timedelta(hours=2),
        )
    )
    return [(a, b) for a, b in rows]


async def upcoming(session: AsyncSession, lead_id: UUID, now: datetime) -> LeadBooking | None:
    """The lead's next booked call that has not ended."""
    return await session.scalar(
        select(LeadBooking)
        .where(
            LeadBooking.lead_id == lead_id,
            LeadBooking.status == "booked",
            LeadBooking.ends_at > now,
        )
        .order_by(LeadBooking.starts_at)
        .limit(1)
    )


@dataclass(frozen=True)
class Page:
    brand: str
    lead_name: str
    times: Times
    zone: str
    free: list[datetime]
    booked: LeadBooking | None


async def page(session: AsyncSession, lead_id: UUID, now: datetime) -> Page:
    """What the public booking page shows a lead. 404 for a lead that is gone, won or lost,
    or a brand that does not take calls (then the page says nothing about the brand)."""
    lead = await session.get(Lead, lead_id)
    if lead is None or lead.stage in {"won", "lost"}:
        raise not_found("booking page")
    brand, times = await times_of(session, lead.brand_id)
    if not times.taking:
        raise not_found("booking page")
    zone = zone_of(brand)
    booked = await upcoming(session, lead.id, now)
    free = free_times(times, zone, await _booked(session, lead.brand_id, now), now)
    return Page(brand.name, lead.display_name, times, zone.key, free, booked)


def _clean(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit] or None


async def book(
    session: AsyncSession,
    ctx: OrgContext,
    lead_id: UUID,
    starts_at: datetime,
    *,
    name: str,
    email: str | None,
    phone: str | None,
    note: str | None,
    now: datetime,
) -> LeadBooking:
    """Books the call at ``starts_at`` (it must still be free) and moves the lead to "Call
    booked". A lead with a call already booked moves it to the new time. A person in
    ``ctx`` books for the lead (``via`` team); otherwise the lead booked on the page.

    409 ``time_taken`` when the time is no longer free. 422 for a missing name or a way to
    reach them. Audit ``lead_booking.booked``; an alert to the lead's owner or to everyone
    who manages contacts."""
    if starts_at.tzinfo is None:
        raise ProblemError(422, "time_zone_required", "the start time needs its time zone")
    starts_at = starts_at.astimezone(UTC)
    the_name = _clean(name, MAX_NAME)
    the_email = _clean(email, MAX_EMAIL)
    the_phone = _clean(phone, MAX_PHONE)
    if the_name is None:
        raise ProblemError(422, "name_required", "your name, so the team knows who to call")
    if the_email is None and the_phone is None:
        raise ProblemError(422, "reach_required", "a phone number or an email to reach you")
    if the_email is not None and not _EMAIL.match(the_email):
        raise ProblemError(422, "invalid_email", "that email does not look right")
    if the_phone is not None and not _PHONE.match(the_phone):
        raise ProblemError(422, "invalid_phone", "that phone number does not look right")
    shown = await page(session, lead_id, now)
    lead = await session.get(Lead, lead_id, with_for_update=True)
    assert lead is not None  # noqa: S101 (page found it)
    moved = shown.booked
    others = [
        (a, b)
        for a, b in await _booked(session, lead.brand_id, now)
        if moved is None or a != moved.starts_at
    ]
    brand, times = await times_of(session, lead.brand_id)
    if starts_at not in free_times(times, zone_of(brand), others, now):
        raise ProblemError(409, "time_taken", "that time is no longer free: pick another")
    if moved is not None:
        moved.status, moved.cancelled_at = "cancelled", now
        moved.cancel_reason = "Moved to a new time."
        await session.flush()
    row = LeadBooking(
        id=uuid7(),
        organization_id=lead.organization_id,
        brand_id=lead.brand_id,
        lead_id=lead.id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=times.call_minutes),
        status="booked",
        via="team" if ctx.user_id is not None else "page",
        booked_by=ctx.user_id,
        name=the_name,
        email=the_email,
        phone=the_phone,
        note=_clean(note, MAX_BOOKING_NOTE),
        data_realm=lead.data_realm,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "time_taken", "that time was just taken: pick another") from None
    local = starts_at.astimezone(zone_of(brand))
    when = f"{local:%a %d %b, %H:%M} ({zone_of(brand).key})"
    lead.stage, lead.stage_by, lead.staged_by, lead.staged_at = "booked", "rule", None, now
    lead.stage_reason = f"Booked a call for {when}."[:MAX_NOTE]
    await audit.record(
        session,
        ctx,
        "lead_booking.booked",
        "lead",
        lead.id,
        {
            "booking_id": str(row.id),
            "starts_at": starts_at.isoformat(),
            "via": row.via,
            "moved_from": moved.starts_at.isoformat() if moved else None,
        },
    )
    await _tell(session, ctx, lead, row, f"Call booked: {lead.display_name}", when)
    return row


async def _tell(
    session: AsyncSession,
    ctx: OrgContext,
    lead: Lead,
    row: LeadBooking,
    title: str,
    when: str,
) -> None:
    link = f"/o/{lead.organization_id}/b/{lead.brand_id}/leads?stage=booked"
    body = f"{when}. {row.name} left a way to reach them."
    key = f"lead-booking:{row.id}:{row.status}"
    if lead.owner_id is not None:
        await alerts.notify(
            session,
            ctx,
            users=[lead.owner_id],
            kind="lead_call_booked",
            title=title,
            body=body,
            link_path=link,
            source_key=key,
            brand_id=lead.brand_id,
        )
    else:
        await alerts.notify_permission(
            session,
            ctx,
            "contacts.manage",
            kind="lead_call_booked",
            title=title,
            body=body,
            link_path=link,
            source_key=key,
            brand_id=lead.brand_id,
            include_actor=False,
        )


async def cancel(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    booking_id: UUID,
    reason: str | None,
    now: datetime,
) -> LeadBooking:
    """Cancels a booked call; the stage rule works out the lead's stage again. Audit
    ``lead_booking.cancelled``. 409 ``not_booked`` for a call already cancelled."""
    row = await session.get(LeadBooking, booking_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("booking")
    if row.status != "booked":
        raise ProblemError(409, "not_booked", "this call is already cancelled")
    row.status, row.cancelled_at = "cancelled", now
    row.cancel_reason = _clean(reason, MAX_BOOKING_NOTE)
    lead = await session.get(Lead, row.lead_id, with_for_update=True)
    assert lead is not None  # noqa: S101 (FK)
    await session.flush()
    if lead.stage == "booked" and await upcoming(session, lead.id, now) is None:
        lead.stage = "checking"
        lead.stage_reason = "The booked call was cancelled."
        await hunter.restage(session, brand_id, [lead], now)
    await audit.record(
        session,
        ctx,
        "lead_booking.cancelled",
        "lead",
        lead.id,
        {"booking_id": str(row.id), "starts_at": row.starts_at.isoformat()},
    )
    return row


async def of_lead(session: AsyncSession, lead_id: UUID, limit: int = 10) -> list[LeadBooking]:
    return list(
        await session.scalars(
            select(LeadBooking)
            .where(LeadBooking.lead_id == lead_id)
            .order_by(LeadBooking.starts_at.desc())
            .limit(limit)
        )
    )


async def next_calls(
    session: AsyncSession, lead_ids: Sequence[UUID], now: datetime
) -> dict[UUID, datetime]:
    """Each lead's next booked call that has not ended, by lead."""
    if not lead_ids:
        return {}
    rows = await session.execute(
        select(LeadBooking.lead_id, func.min(LeadBooking.starts_at))
        .where(
            LeadBooking.lead_id.in_(lead_ids),
            LeadBooking.status == "booked",
            LeadBooking.ends_at > now,
        )
        .group_by(LeadBooking.lead_id)
    )
    return {lead_id: at for lead_id, at in rows}


MAX_RANGE: Final = timedelta(days=62)


async def between(
    session: AsyncSession,
    brand_id: UUID,
    start: datetime,
    end: datetime,
    *,
    with_cancelled: bool = False,
    limit: int = 500,
) -> list[tuple[LeadBooking, str]]:
    """The brand's calls starting in [start, end), soonest first, with each lead's name.
    422 ``invalid_range`` for an end before the start or more than 62 days."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ProblemError(422, "time_zone_required", "from and to need their time zone")
    if end <= start or end - start > MAX_RANGE:
        raise ProblemError(422, "invalid_range", "to comes after from, at most 62 days later")
    stmt = (
        select(LeadBooking, Lead.display_name)
        .join(Lead, Lead.id == LeadBooking.lead_id)
        .where(
            LeadBooking.brand_id == brand_id,
            LeadBooking.starts_at >= start,
            LeadBooking.starts_at < end,
        )
        .order_by(LeadBooking.starts_at, LeadBooking.id)
        .limit(limit)
    )
    if not with_cancelled:
        stmt = stmt.where(LeadBooking.status == "booked")
    return [(row, name) for row, name in await session.execute(stmt)]


# Stages a booking link is offered in: they asked about buying, or are ready to buy.
OFFER_STAGES: Final = frozenset({"checking", "ready"})


def url_for(settings: Settings, lead: Lead) -> str:
    """The lead's booking page (its signed token names the organization and the lead)."""
    token = tokens.token(
        settings.payment_link_token_key, lead.organization_id, lead.id, tokens.BOOK_PURPOSE
    )
    return f"{settings.web_base}/book/{token}"
