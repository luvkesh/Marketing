"""Tracked UPI payment links and QR codes (backlog EP.1, ``mos.paylinks``).

Reading needs ``analytics.read``; making and archiving links ``planning.write``; naming the
UPI ID the brand is paid on ``payments.manage`` (owners only); recording a payment against
a link, or undoing one, ``data.manage`` (it is a measurement input, like an orders file).
The public page of a link has no sign-in: its signed token is the only credential and
grants nothing but reading what the page shows and counting the open.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.api.tracked_link_routes import public_limit
from mos.connectors.razorpay import events as razorpay_events
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.measurement.values import MetricValue
from mos.paylinks import payments, provider, qr, service, short, tokens
from mos.paylinks.models import (
    PaymentLink,
    PaymentLinkPayment,
    PaymentPayee,
    PaymentProviderEvent,
)
from mos.recovery import service as recovery
from mos.review_asks import service as review_asks
from mos.tenancy.models import Brand
from mos.vault.secrets import Keyring

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["payment links"])
public_router = APIRouter(prefix="/api/v1/pay", tags=["payment links"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
SetPayee = Annotated[BrandScope, Depends(brand_scope("payments.manage"))]
Record = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
NO_PAYMENT = "no payment has been recorded against this link"
NOTE = (
    "Payments a person recorded against the link or the brand's Razorpay account reported; "
    "undone ones are left out."
)
Token = Annotated[
    str, Path(min_length=tokens.LENGTH, max_length=tokens.LENGTH, pattern=r"^[A-Za-z0-9_-]+$")
]


class PayeeOut(BaseModel):
    upi_id: str
    payee_name: str
    merchant: bool
    updated_at: datetime
    updated_by: UUID | None


class LinkOut(BaseModel):
    id: UUID
    code: str = Field(description="Written into each payment's note; what payments are matched by.")
    name: str
    placement: service.Placement
    amount_minor: int | None = Field(description="Paise; null when the payer types the amount.")
    currency: str
    note: str | None
    campaign_id: UUID | None
    status: service.Status
    page_url: str = Field(description="The link to share: a page with the QR code and a button.")
    upi_uri: str = Field(description="The UPI address a UPI app opens; what the UPI QR holds.")
    payee_current: bool = Field(
        description="False when the brand's UPI ID changed after the link was made: a UPI QR "
        "code printed before the change still pays the old UPI ID."
    )
    opens: int = Field(description="Times the page was opened in a browser.")
    payments: int = Field(description="Counted payments (undone ones left out).")
    received: MetricValue = Field(description="Money received; unavailable with no payment.")
    razorpay_qr_id: str | None = Field(
        description="The brand's Razorpay QR code whose payments are counted on this link."
    )
    created_by: UUID | None
    created_at: datetime
    archived_at: datetime | None


class PublicLinkOut(BaseModel):
    brand: str = Field(description="The business's public name (the brand's name).")
    active: bool = Field(description="False once archived: the page offers no payment.")
    payee_name: str
    upi_id: str
    amount_minor: int | None
    currency: str
    note: str | None
    code: str
    upi_uri: str


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _payee_out(row: PaymentPayee) -> PayeeOut:
    return PayeeOut(
        upi_id=row.upi_id,
        payee_name=row.payee_name,
        merchant=row.merchant,
        updated_at=row.updated_at,
        updated_by=row.updated_by,
    )


def _page_url(settings: Settings, row: PaymentLink, short_code: str | None = None) -> str:
    """The short address when the link has one (links made before short addresses do
    not), else the long one. Both lead to the same page for good."""
    if short_code is not None:
        return f"{settings.short_link_base}/{short_code}"
    token = tokens.token(settings.payment_link_token_key, row.organization_id, row.id)
    return f"{settings.payment_page_base}/{token}"


def _received(
    total: payments.Total | None, context: dict[str, str], reason: str = NO_PAYMENT
) -> MetricValue:
    return MetricValue(
        kpi="payment_link_received",
        version=1,
        status="ok" if total is not None else "unavailable",
        value=None if total is None else str(total.received_minor),
        unit="minor_units",
        currency="INR",
        classification="calculated" if total is not None else "unavailable",
        reason=None if total is not None else reason,
        notes=[NOTE],
        rows=0 if total is None else total.payments,
        context=context,
        data_realm="live",
    )


def _link_out(
    settings: Settings,
    row: PaymentLink,
    to: PaymentPayee,
    opens: int,
    total: payments.Total | None = None,
    short_code: str | None = None,
) -> LinkOut:
    return LinkOut(
        id=row.id,
        code=row.code,
        name=row.name,
        placement=row.placement,
        amount_minor=row.amount_minor,
        currency=row.currency,
        note=row.note,
        campaign_id=row.campaign_id,
        status=row.status,
        page_url=_page_url(settings, row, short_code),
        upi_uri=service.upi_uri(row, to),
        payee_current=to.updated_at <= row.created_at,
        opens=opens,
        payments=0 if total is None else total.payments,
        received=_received(total, {"link_id": str(row.id)}),
        razorpay_qr_id=row.razorpay_qr_id,
        created_by=row.created_by,
        created_at=row.created_at,
        archived_at=row.archived_at,
    )


async def _payee(session: Any, brand_id: UUID) -> PaymentPayee:
    to = await service.payee(session, brand_id)
    if to is None:  # pragma: no cover - a link cannot exist without one
        raise not_found("payee")
    return to


async def _one(session: Any, settings: Settings, row: PaymentLink) -> LinkOut:
    opens = await service.opens(session, row.brand_id, [row.id])
    totals = await payments.totals(session, row.brand_id, [row.id])
    to = await _payee(session, row.brand_id)
    codes = await short.codes(session, "pay", [row.id])
    return _link_out(settings, row, to, opens.get(row.id, 0), totals.get(row.id), codes.get(row.id))


@router.get("/payment-payee", response_model=PayeeOut | None)
async def get_payee(s: Read, maker: Maker) -> PayeeOut | None:
    """Where the brand's UPI payments go; null until an owner sets it."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.payee(session, s.brand_id)
        return None if row is None else _payee_out(row)


@router.put("/payment-payee", response_model=PayeeOut)
async def set_payee(
    body: service.PayeeIn, s: SetPayee, recent: RecentSignIn, maker: Maker
) -> PayeeOut:
    """Set or change the UPI ID and the name payers see (owners, with a second factor used
    in the last minutes: a changed UPI ID redirects money). Every link's page pays the new
    UPI ID from then on; UPI QR codes printed before still pay the old one. 422
    ``invalid_upi_id``, ``invalid_payee_name``."""
    recent.require("payments.manage")
    async with tenant_session(s.ctx, maker) as session:
        return _payee_out(await service.set_payee(session, s.ctx, s.brand_id, body))


@router.post("/payment-links", response_model=LinkOut, status_code=201)
async def create_link(body: service.LinkIn, s: Write, request: Request, maker: Maker) -> LinkOut:
    """Make a link. 409 ``payee_required`` until an owner sets the UPI ID; 422
    ``unknown_campaign``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create(session, s.ctx, s.brand_id, body)
        code = await short.ensure(session, s.ctx, s.brand_id, "pay", row.id)
        to = await _payee(session, s.brand_id)
        return _link_out(_settings(request), row, to, 0, short_code=code)


@router.get("/payment-links", response_model=list[LinkOut])
async def list_links(
    s: Read,
    request: Request,
    maker: Maker,
    status: Annotated[service.Status | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[LinkOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.listed(session, s.brand_id, status=status, limit=limit, offset=offset)
        if not rows:
            return []
        to = await _payee(session, s.brand_id)
        ids = [r.id for r in rows]
        opens = await service.opens(session, s.brand_id, ids)
        totals = await payments.totals(session, s.brand_id, ids)
        codes = await short.codes(session, "pay", ids)
        return [
            _link_out(
                _settings(request), r, to, opens.get(r.id, 0), totals.get(r.id), codes.get(r.id)
            )
            for r in rows
        ]


@router.get("/payment-links/{link_id}", response_model=LinkOut)
async def get_link(link_id: UUID, s: Read, request: Request, maker: Maker) -> LinkOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, link_id)
        return await _one(session, _settings(request), row)


@router.post("/payment-links/{link_id}/archive", response_model=LinkOut)
async def archive_link(link_id: UUID, s: Write, request: Request, maker: Maker) -> LinkOut:
    """The link's page stops offering payment; again changes nothing. A UPI QR code already
    printed still opens the payer's UPI app."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.archive(session, s.ctx, s.brand_id, link_id, now=datetime.now(UTC))
        return await _one(session, _settings(request), row)


@router.get(
    "/payment-links/{link_id}/qr",
    response_class=Response,
    responses={200: {"content": {"image/svg+xml": {}, "image/png": {}}}},
)
async def link_qr(
    link_id: UUID,
    s: Read,
    request: Request,
    maker: Maker,
    holds: Annotated[
        Literal["upi", "page"],
        Query(
            description="upi: the UPI address, for a poster scanned with a UPI app. "
            "page: the link's page, for a phone camera."
        ),
    ] = "upi",
    format: Annotated[qr.Format, Query()] = "svg",
) -> Response:
    """The link's QR code as an image. 409 ``link_archived``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, link_id)
        if row.status != "active":
            raise ProblemError(409, "link_archived", "an archived link has no QR code")
        to = await _payee(session, s.brand_id)
        if holds == "upi":
            text = service.upi_uri(row, to)
        else:
            codes = await short.codes(session, "pay", [row.id])
            text = _page_url(_settings(request), row, codes.get(row.id))
    return Response(
        qr.image(text, format),
        media_type=qr.MEDIA_TYPES[format],
        headers={
            "Content-Disposition": f'inline; filename="{row.code}-{holds}.{format}"',
            "Cache-Control": "private, no-store",
        },
    )


# --- payments -----------------------------------------------------------------------------


class PaymentOut(BaseModel):
    id: UUID
    link_id: UUID
    amount_minor: int
    currency: str
    paid_at: datetime
    reference: str
    source: Literal["manual", "razorpay"] = Field(
        description="manual: a person recorded it; razorpay: the Razorpay account reported it."
    )
    status: Literal["counted", "undone"]
    order_id: UUID = Field(description="The first-party order Sales and the Money page count.")
    recorded_by: UUID | None
    created_at: datetime
    undone_at: datetime | None
    undone_reason: str | None


class LinkTotalOut(BaseModel):
    link_id: UUID
    code: str
    name: str
    placement: service.Placement
    campaign_id: UUID | None
    payments: int
    received: MetricValue


class SummaryOut(BaseModel):
    start: datetime | None
    end: datetime | None
    payments: int
    received: MetricValue = Field(
        description="All links together; unavailable when no payment was recorded."
    )
    links: list[LinkTotalOut] = Field(description="Links with a payment, most money first.")


def _payment_out(row: PaymentLinkPayment) -> PaymentOut:
    return PaymentOut(
        id=row.id,
        link_id=row.link_id,
        amount_minor=row.amount_minor,
        currency=row.currency,
        paid_at=row.paid_at,
        reference=row.reference,
        source=row.source,
        status=row.status,
        order_id=row.order_id,
        recorded_by=row.recorded_by,
        created_at=row.created_at,
        undone_at=row.undone_at,
        undone_reason=row.undone_reason,
    )


@router.get("/payment-links-summary", response_model=SummaryOut)
async def payment_links_summary(
    s: Read,
    maker: Maker,
    start: Annotated[datetime | None, Query(description="Inclusive; paid at or after.")] = None,
    end: Annotated[datetime | None, Query(description="Exclusive.")] = None,
    first_day: Annotated[
        date | None,
        Query(
            description="With last_day, instead of start and end: full days in the brand's zone."
        ),
    ] = None,
    last_day: Annotated[date | None, Query(description="Included.")] = None,
) -> SummaryOut:
    """Money received per link from payments paid in the window (all time without one).
    These payments are also first-party orders, so they are already inside Sales and the
    Money page's totals: never add this to those."""
    days = first_day is not None or last_day is not None
    if days and (first_day is None or last_day is None or start is not None or end is not None):
        raise ProblemError(
            422, "invalid_window", "give first_day and last_day together, without start or end"
        )
    for value in (start, end):
        if value is not None and value.tzinfo is None:
            raise ProblemError(422, "invalid_window", "times need a time zone")
    async with tenant_session(s.ctx, maker) as session:
        if first_day is not None and last_day is not None:
            zone = ZoneInfo(
                await session.scalar(select(Brand.timezone).where(Brand.id == s.brand_id)) or "UTC"
            )
            start = datetime.combine(first_day, time(), zone)
            end = datetime.combine(last_day + timedelta(days=1), time(), zone)
        if start is not None and end is not None and end <= start:
            raise ProblemError(422, "invalid_window", "end is after start")
        totals = await payments.totals(session, s.brand_id, start=start, end=end)
        rows = await service.by_ids(session, s.brand_id, list(totals))
    context = {
        **({} if start is None else {"start": start.isoformat()}),
        **({} if end is None else {"end": end.isoformat()}),
    }
    links = [
        LinkTotalOut(
            link_id=r.id,
            code=r.code,
            name=r.name,
            placement=r.placement,
            campaign_id=r.campaign_id,
            payments=totals[r.id].payments,
            received=_received(totals[r.id], {**context, "link_id": str(r.id)}),
        )
        for r in rows
    ]
    links.sort(key=lambda x: (-totals[x.link_id].received_minor, x.code))
    whole = (
        payments.Total(
            sum(t.payments for t in totals.values()),
            sum(t.received_minor for t in totals.values()),
        )
        if totals
        else None
    )
    return SummaryOut(
        start=start,
        end=end,
        payments=0 if whole is None else whole.payments,
        received=_received(whole, context, "no payment was recorded against a link here"),
        links=links,
    )


@router.post("/payment-links/{link_id}/payments", response_model=PaymentOut, status_code=201)
async def record_payment(
    link_id: UUID, body: payments.PaymentIn, s: Record, request: Request, maker: Maker
) -> PaymentOut:
    """Count a payment that came by this link: it becomes a first-party order. 409
    ``reference_taken`` (the payment is already recorded); 422 ``invalid_reference``,
    ``amount_mismatch`` (a fixed-amount link), ``invalid_time`` (no time zone, or in the
    future)."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        row = await payments.record(
            session, s.ctx, keyring, s.brand_id, link_id, body, now=datetime.now(UTC)
        )
        await recovery.orders_arrived(session, s.ctx, s.brand_id)
        await review_asks.orders_arrived(session, s.ctx, s.brand_id, keyring)
        return _payment_out(row)


@router.get("/payment-links/{link_id}/payments", response_model=list[PaymentOut])
async def list_payments(
    link_id: UUID,
    s: Read,
    maker: Maker,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[PaymentOut]:
    """Newest first, undone ones included."""
    async with tenant_session(s.ctx, maker) as session:
        await service.get(session, s.brand_id, link_id)
        rows = await payments.listed(session, s.brand_id, link_id, limit=limit, offset=offset)
        return [_payment_out(r) for r in rows]


@router.post("/payment-links/{link_id}/payments/{payment_id}/undo", response_model=PaymentOut)
async def undo_payment(
    link_id: UUID,
    payment_id: UUID,
    body: payments.UndoIn,
    s: Record,
    request: Request,
    maker: Maker,
) -> PaymentOut:
    """Take a payment recorded by mistake out of the totals (its order is refunded in
    full, never deleted); again changes nothing."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        row = await payments.undo(
            session, s.ctx, keyring, s.brand_id, link_id, payment_id, body, now=datetime.now(UTC)
        )
        # An undone payment is not an order: its points and referral are taken back.
        await recovery.orders_arrived(session, s.ctx, s.brand_id)
        return _payment_out(row)


# --- payments counted by themselves (Razorpay) ------------------------------------------


class ProviderEventOut(BaseModel):
    event: str
    outcome: Literal["counted", "already_counted", "unmatched", "ignored", "refused"]
    detail: str | None
    received_at: datetime


class ProviderOut(BaseModel):
    provider: Literal["razorpay"]
    webhook_url: str = Field(description="The address to enter as the webhook in Razorpay.")
    events: list[str] = Field(description="The events to tick for the webhook in Razorpay.")
    secret_made_at: datetime | None = Field(
        description="When the current webhook secret was made; null: none yet."
    )
    last_event: ProviderEventOut | None = Field(
        description="The last event Razorpay sent with a good signature, and what we did."
    )


class ProviderSecretOut(BaseModel):
    secret: str = Field(description="Shown once: enter it as the webhook's secret in Razorpay.")
    webhook_url: str
    events: list[str]
    previous_works_until: datetime | None = Field(
        description="The secret this one replaces still works until then."
    )


class RazorpayQrIn(BaseModel):
    qr_id: str | None = Field(
        max_length=40, description="The QR code's id in Razorpay (qr_...); null forgets it."
    )


class HookOut(BaseModel):
    outcome: Literal["counted", "already_counted", "unmatched", "ignored", "refused"]
    repeated: bool


def _hook_url(settings: Settings, org_id: UUID, brand_id: UUID) -> str:
    token = tokens.hook_token(settings.payment_link_token_key, org_id, brand_id)
    return f"{settings.payment_page_base}/hooks/razorpay/{token}"


def _event_out(row: PaymentProviderEvent | None) -> ProviderEventOut | None:
    if row is None:
        return None
    return ProviderEventOut(
        event=row.event, outcome=row.outcome, detail=row.detail, received_at=row.received_at
    )


@router.get("/payment-provider", response_model=ProviderOut)
async def get_payment_provider(s: Read, request: Request, maker: Maker) -> ProviderOut:
    """How the brand's own Razorpay account reports payments to us, and whether it has."""
    async with tenant_session(s.ctx, maker) as session:
        key = await provider.active(session, s.brand_id)
        last = await provider.last_event(session, s.brand_id)
    return ProviderOut(
        provider="razorpay",
        webhook_url=_hook_url(_settings(request), s.ctx.org_id, s.brand_id),
        events=list(provider.EVENTS),
        secret_made_at=None if key is None else key.created_at,
        last_event=_event_out(last),
    )


@router.post("/payment-provider/secret", response_model=ProviderSecretOut, status_code=201)
async def make_payment_provider_secret(
    s: SetPayee, recent: RecentSignIn, request: Request, maker: Maker
) -> ProviderSecretOut:
    """A new webhook secret, shown once (owners, with a second factor used in the last
    minutes: whoever holds it can report payments). It replaces the current one, which
    keeps working for a day."""
    recent.require("payments.manage")
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        issued = await provider.issue(session, s.ctx, keyring, s.brand_id, now=datetime.now(UTC))
    return ProviderSecretOut(
        secret=issued.secret,
        webhook_url=_hook_url(_settings(request), s.ctx.org_id, s.brand_id),
        events=list(provider.EVENTS),
        previous_works_until=None if issued.replaced is None else issued.replaced.usable_until,
    )


@router.put("/payment-links/{link_id}/razorpay-qr", response_model=LinkOut)
async def set_razorpay_qr(
    link_id: UUID, body: RazorpayQrIn, s: SetPayee, request: Request, maker: Maker
) -> LinkOut:
    """Name the QR code the brand made for this link in its Razorpay account: payments
    Razorpay reports on it are counted here (owners). 409 ``qr_taken``; 422
    ``invalid_qr_id``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await provider.set_qr(session, s.ctx, s.brand_id, link_id, body.qr_id)
        return await _one(session, _settings(request), row)


@public_router.post("/hooks/razorpay/{token}", response_model=HookOut)
async def razorpay_webhook(token: Token, request: Request, maker: Maker) -> HookOut:
    """Where a brand's Razorpay account sends its events. The signature
    (``X-Razorpay-Signature``, over the body as sent) is checked with the brand's webhook
    secret before anything is read: 401 without a good one. A repeated event changes
    nothing. 404 for an address that is not ours. Payments made to a suspended
    organization are still recorded (inbound data from Razorpay), though its pages no
    longer answer."""
    found = tokens.read_hook(_settings(request).payment_link_token_key, token)
    if found is None:
        raise not_found("webhook")
    org_id, brand_id = found
    body = await request.body()
    if len(body) > razorpay_events.MAX_BODY:
        raise ProblemError(413, "too_large", "the event is too large")
    signature = request.headers.get(razorpay_events.SIGNATURE_HEADER, "")
    event_id = request.headers.get(razorpay_events.EVENT_ID_HEADER, "")
    keyring: Keyring = request.app.state.secret_keyring
    ctx = OrgContext(org_id, "system", None)
    now = datetime.now(UTC)
    async with tenant_session(ctx, maker) as session:
        if not signature or not await provider.signed(
            session, keyring, brand_id, body, signature, now=now
        ):
            raise ProblemError(401, "bad_signature", "the signature does not match")
        event = razorpay_events.parse(body)
        if event is None:
            raise ProblemError(422, "not_an_event", "the body is not an event")
        done = await provider.receive(session, ctx, keyring, brand_id, event_id, event, now=now)
        if done.outcome == "counted" and not done.repeated:
            await recovery.orders_arrived(session, ctx, brand_id)
            await review_asks.orders_arrived(session, ctx, brand_id, keyring)
    return HookOut(outcome=done.outcome, repeated=done.repeated)


# --- the public page ----------------------------------------------------------------------


def _named(request: Request, token: str) -> tuple[UUID, UUID]:
    found = tokens.read(_settings(request).payment_link_token_key, token)
    if found is None:
        raise not_found("payment link")
    return found


@public_router.get("/{token}", response_model=PublicLinkOut)
async def read_payment_page(token: Token, request: Request, maker: Maker) -> Any:
    """What a link's page shows: who is paid, how much and the UPI address. Changes
    nothing. 404 for a link that is not ours or whose organization is not active
    (suspended or being deleted)."""
    org_id, link_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await service.serving(session, org_id):
            raise not_found("payment link")
        return await service.public(session, link_id)


@public_router.get(
    "/{token}/qr",
    response_class=Response,
    responses={200: {"content": {"image/svg+xml": {}}}},
)
async def payment_page_qr(token: Token, request: Request, maker: Maker) -> Response:
    """The UPI QR code the page shows (SVG), for scanning from another screen. 404 for a
    link that is not ours or is archived."""
    org_id, link_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await service.serving(session, org_id):
            raise not_found("payment link")
        shown = await service.public(session, link_id)
    if not shown.active:
        raise not_found("payment link")
    return Response(
        qr.image(shown.upi_uri, "svg"),
        media_type=qr.MEDIA_TYPES["svg"],
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@public_router.post("/{token}/opened", status_code=204)
async def count_payment_page_open(token: Token, request: Request, maker: Maker) -> Response:
    """Counts one open of the page (the page calls it from the browser, so link previews
    and scanners that do not run scripts are not counted). 404 for a link that is not ours
    or is archived."""
    org_id, link_id = _named(request, token)
    # Over the request limit for this link, the open is not counted (bug t2-9).
    count = await public_limit(request, "opened", str(link_id))
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await service.serving(session, org_id) or not await service.opened(
            session, org_id, link_id, now=datetime.now(UTC), count=count
        ):
            raise not_found("payment link")
    return Response(status_code=204)
