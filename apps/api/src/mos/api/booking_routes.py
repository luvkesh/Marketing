"""Lead Hunter part 3 (backlog L.3.1): when a brand takes calls, each lead's booking link,
calls booked by the team, and the public booking page.

The public page has no sign-in: its signed token (``paylinks.tokens.BOOK_PURPOSE``) names
the organization and the lead and grants only what the page shows (the brand's name, the
call's title and the free times) and booking one call for that lead. A lead who is won or
lost, a brand that does not take calls, or an organization that is not active answers 404.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.api.lead_routes import booking_url
from mos.api.tracked_link_routes import public_limit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.leads import booking, hunter
from mos.leads.booking_models import LeadBooking
from mos.paylinks import service as paylinks
from mos.paylinks import tokens

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["leads"])
public_router = APIRouter(prefix="/api/v1/book", tags=["leads"])
Read = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]
Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
Span = Annotated[list[Clock], Field(min_length=2, max_length=2)]
CallMinutes = Literal[15, 20, 30, 45, 60]
GapMinutes = Literal[0, 5, 10, 15, 30]


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


class BookingTimesOut(BaseModel):
    taking: bool = Field(description="Whether leads can book calls on their booking page.")
    title: str
    where: str = Field(description="How the call happens, as the lead reads it.")
    call_minutes: int
    gap_minutes: int
    days_ahead: int
    notice_hours: int
    hours: dict[str, list[list[str]]] = Field(
        description='ISO weekday ("1" Monday to "7" Sunday) to ["HH:MM", "HH:MM"] spans.'
    )
    time_zone: str = Field(description="The brand's time zone, which the hours are in.")
    saved: bool = Field(description="False: nothing saved yet; these are the starting values.")


class BookingTimesIn(BaseModel):
    taking: bool | None = None
    title: str | None = Field(default=None, max_length=120)
    where: str | None = Field(default=None, max_length=300)
    call_minutes: CallMinutes | None = None
    gap_minutes: GapMinutes | None = None
    days_ahead: int | None = Field(default=None, ge=1, le=30)
    notice_hours: int | None = Field(default=None, ge=0, le=72)
    hours: dict[str, Annotated[list[Span], Field(max_length=4)]] | None = None


class BookingOut(BaseModel):
    id: UUID
    lead_id: UUID
    starts_at: datetime
    ends_at: datetime
    status: Literal["booked", "cancelled"]
    via: Literal["page", "team"]
    booked_by: UUID | None
    name: str
    email: str | None
    phone: str | None
    note: str | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    created_at: datetime


class BookedCallOut(BookingOut):
    lead_name: str = Field(description="The lead's name as the brand knows it.")


class BookedCallsOut(BaseModel):
    calls: list[BookedCallOut]
    time_zone: str = Field(description="The brand's time zone, to draw the calls in.")


class BookingLinkOut(BaseModel):
    url: str = Field(description="The lead's booking page. Send it in a reply to them.")
    taking: bool = Field(description="False: the page answers 404 until calls are turned on.")
    bookings: list[BookingOut]


class BookIn(BaseModel):
    starts_at: datetime = Field(description="One of the free times, with its time zone.")
    name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=500)


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class PublicBookedOut(BaseModel):
    starts_at: datetime
    ends_at: datetime


class PublicBookingOut(BaseModel):
    brand: str = Field(description="The business's public name.")
    name: str = Field(description="The lead's name as the brand knows it, to greet them.")
    title: str
    where: str
    call_minutes: int
    time_zone: str = Field(description="The brand's time zone; the page shows both zones.")
    free: list[datetime] = Field(description="Start times that are free, soonest first.")
    booked: PublicBookedOut | None = Field(
        description="Their call already booked, if any. Booking again moves it."
    )


def _times_out(times: booking.Times, zone: str) -> BookingTimesOut:
    return BookingTimesOut(
        taking=times.taking,
        title=times.title,
        where=times.where,
        call_minutes=times.call_minutes,
        gap_minutes=times.gap_minutes,
        days_ahead=times.days_ahead,
        notice_hours=times.notice_hours,
        hours=times.hours,
        time_zone=zone,
        saved=times.saved,
    )


def booking_out(row: LeadBooking) -> BookingOut:
    return BookingOut.model_validate(row, from_attributes=True)


@router.get("/lead-hunter/booking-times", response_model=BookingTimesOut)
async def get_booking_times(s: Read, maker: Maker) -> Any:
    """When the brand takes calls (or the starting values when nothing is saved)."""
    async with tenant_session(s.ctx, maker) as session:
        brand, times = await booking.times_of(session, s.brand_id)
        return _times_out(times, booking.zone_of(brand).key)


@router.put("/lead-hunter/booking-times", response_model=BookingTimesOut)
async def save_booking_times(s: Manage, maker: Maker, body: BookingTimesIn) -> Any:
    """Saves what is sent over what is kept. Turning calls on needs some hours."""
    async with tenant_session(s.ctx, maker) as session:
        times = await booking.save_times(
            session, s.ctx, s.brand_id, body.model_dump(exclude_none=True)
        )
        brand, _ = await booking.times_of(session, s.brand_id)
        return _times_out(times, booking.zone_of(brand).key)


@router.get("/lead-hunter/leads/{lead_id}/booking", response_model=BookingLinkOut)
async def get_booking_link(s: Manage, maker: Maker, request: Request, lead_id: UUID) -> Any:
    """The lead's booking page address and their calls, newest first."""
    settings = _settings(request)
    async with tenant_session(s.ctx, maker) as session:
        lead = await hunter.get(session, s.brand_id, lead_id)
        _, times = await booking.times_of(session, s.brand_id)
        rows = await booking.of_lead(session, lead.id)
        return BookingLinkOut(
            url=booking_url(settings, lead),
            taking=times.taking,
            bookings=[booking_out(r) for r in rows],
        )


@router.post("/lead-hunter/leads/{lead_id}/bookings", response_model=BookingOut, status_code=201)
async def book_for_lead(s: Manage, maker: Maker, lead_id: UUID, body: BookIn) -> Any:
    """A team member books a free time for the lead (after a call or a chat). 409
    ``time_taken`` when the time is no longer free."""
    async with tenant_session(s.ctx, maker) as session:
        lead = await hunter.get(session, s.brand_id, lead_id)
        row = await booking.book(
            session,
            s.ctx,
            lead.id,
            body.starts_at,
            name=body.name,
            email=body.email,
            phone=body.phone,
            note=body.note,
            now=datetime.now(UTC),
        )
        return booking_out(row)


@router.get("/lead-hunter/bookings", response_model=BookedCallsOut)
async def list_bookings(
    s: Read,
    maker: Maker,
    start: Annotated[datetime, Query(alias="from")],
    end: Annotated[datetime, Query(alias="to")],
    cancelled: bool = False,
) -> Any:
    """The brand's calls starting from ``from`` up to ``to`` (at most 62 days), soonest
    first; cancelled ones only with ``cancelled=true``."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await booking.between(session, s.brand_id, start, end, with_cancelled=cancelled)
        brand, _ = await booking.times_of(session, s.brand_id)
        return BookedCallsOut(
            calls=[
                BookedCallOut(**booking_out(row).model_dump(), lead_name=name) for row, name in rows
            ],
            time_zone=booking.zone_of(brand).key,
        )


@router.post("/lead-hunter/bookings/{booking_id}/cancel", response_model=BookingOut)
async def cancel_booking(s: Manage, maker: Maker, booking_id: UUID, body: CancelIn) -> Any:
    """Cancels a booked call; the lead's stage is worked out again."""
    async with tenant_session(s.ctx, maker) as session:
        row = await booking.cancel(
            session, s.ctx, s.brand_id, booking_id, body.reason, datetime.now(UTC)
        )
        return booking_out(row)


def _lead_of(request: Request, token: str) -> tuple[UUID, UUID]:
    found = tokens.read(_settings(request).payment_link_token_key, token, tokens.BOOK_PURPOSE)
    if found is None:
        raise not_found("booking page")
    return found


def _public(shown: booking.Page) -> PublicBookingOut:
    return PublicBookingOut(
        brand=shown.brand,
        name=shown.lead_name,
        title=shown.times.title,
        where=shown.times.where,
        call_minutes=shown.times.call_minutes,
        time_zone=shown.zone,
        free=shown.free,
        booked=(
            PublicBookedOut(starts_at=shown.booked.starts_at, ends_at=shown.booked.ends_at)
            if shown.booked
            else None
        ),
    )


@public_router.get("/{token}", response_model=PublicBookingOut)
async def read_booking_page(token: Token, request: Request, maker: Maker) -> Any:
    """What a lead's booking page shows. Changes nothing."""
    org_id, lead_id = _lead_of(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await paylinks.serving(session, org_id):
            raise not_found("booking page")
        return _public(await booking.page(session, lead_id, datetime.now(UTC)))


@public_router.post("/{token}", response_model=PublicBookingOut)
async def book_on_page(token: Token, request: Request, maker: Maker, body: BookIn) -> Any:
    """The lead books one of the free times (a call already booked moves to it). 409
    ``time_taken`` when someone took it first; 429 past the request limit."""
    org_id, lead_id = _lead_of(request, token)
    if not await public_limit(request, "book", str(lead_id)):
        raise ProblemError(429, "too_many_requests", "too many tries: wait a minute")
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await paylinks.serving(session, org_id):
            raise not_found("booking page")
        now = datetime.now(UTC)
        await booking.book(
            session,
            OrgContext(org_id, "system", None),
            lead_id,
            body.starts_at,
            name=body.name,
            email=body.email,
            phone=body.phone,
            note=body.note,
            now=now,
        )
        return _public(await booking.page(session, lead_id, now))
