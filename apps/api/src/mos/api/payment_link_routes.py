"""Tracked UPI payment links and QR codes (backlog EP.1, ``mos.paylinks``).

Reading needs ``analytics.read``; making and archiving links ``planning.write``; naming the
UPI ID the brand is paid on ``payments.manage`` (owners only). The public page of a link
has no sign-in: its signed token is the only credential and grants nothing but reading
what the page shows and counting the open.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.paylinks import qr, service, tokens
from mos.paylinks.models import PaymentLink, PaymentPayee

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["payment links"])
public_router = APIRouter(prefix="/api/v1/pay", tags=["payment links"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
SetPayee = Annotated[BrandScope, Depends(brand_scope("payments.manage"))]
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
    created_by: UUID | None
    created_at: datetime
    archived_at: datetime | None


class PublicLinkOut(BaseModel):
    brand: str
    name: str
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


def _page_url(settings: Settings, row: PaymentLink) -> str:
    token = tokens.token(settings.payment_link_token_key, row.organization_id, row.id)
    return f"{settings.payment_page_base}/{token}"


def _link_out(settings: Settings, row: PaymentLink, to: PaymentPayee, opens: int) -> LinkOut:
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
        page_url=_page_url(settings, row),
        upi_uri=service.upi_uri(row, to),
        payee_current=to.updated_at <= row.created_at,
        opens=opens,
        created_by=row.created_by,
        created_at=row.created_at,
        archived_at=row.archived_at,
    )


async def _payee(session: Any, brand_id: UUID) -> PaymentPayee:
    to = await service.payee(session, brand_id)
    if to is None:  # pragma: no cover - a link cannot exist without one
        raise not_found("payee")
    return to


@router.get("/payment-payee", response_model=PayeeOut | None)
async def get_payee(s: Read, maker: Maker) -> PayeeOut | None:
    """Where the brand's UPI payments go; null until an owner sets it."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.payee(session, s.brand_id)
        return None if row is None else _payee_out(row)


@router.put("/payment-payee", response_model=PayeeOut)
async def set_payee(body: service.PayeeIn, s: SetPayee, maker: Maker) -> PayeeOut:
    """Set or change the UPI ID and the name payers see (owners). Every link's page pays
    the new UPI ID from then on; UPI QR codes printed before still pay the old one. 422
    ``invalid_upi_id``, ``invalid_payee_name``."""
    async with tenant_session(s.ctx, maker) as session:
        return _payee_out(await service.set_payee(session, s.ctx, s.brand_id, body))


@router.post("/payment-links", response_model=LinkOut, status_code=201)
async def create_link(body: service.LinkIn, s: Write, request: Request, maker: Maker) -> LinkOut:
    """Make a link. 409 ``payee_required`` until an owner sets the UPI ID; 422
    ``unknown_campaign``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.create(session, s.ctx, s.brand_id, body)
        return _link_out(_settings(request), row, await _payee(session, s.brand_id), 0)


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
        opens = await service.opens(session, s.brand_id, [r.id for r in rows])
        return [_link_out(_settings(request), r, to, opens.get(r.id, 0)) for r in rows]


@router.get("/payment-links/{link_id}", response_model=LinkOut)
async def get_link(link_id: UUID, s: Read, request: Request, maker: Maker) -> LinkOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.get(session, s.brand_id, link_id)
        opens = await service.opens(session, s.brand_id, [row.id])
        to = await _payee(session, s.brand_id)
        return _link_out(_settings(request), row, to, opens.get(row.id, 0))


@router.post("/payment-links/{link_id}/archive", response_model=LinkOut)
async def archive_link(link_id: UUID, s: Write, request: Request, maker: Maker) -> LinkOut:
    """The link's page stops offering payment; again changes nothing. A UPI QR code already
    printed still opens the payer's UPI app."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.archive(session, s.ctx, s.brand_id, link_id, now=datetime.now(UTC))
        opens = await service.opens(session, s.brand_id, [row.id])
        to = await _payee(session, s.brand_id)
        return _link_out(_settings(request), row, to, opens.get(row.id, 0))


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
        text = service.upi_uri(row, to) if holds == "upi" else _page_url(_settings(request), row)
    return Response(
        qr.image(text, format),
        media_type=qr.MEDIA_TYPES[format],
        headers={
            "Content-Disposition": f'inline; filename="{row.code}-{holds}.{format}"',
            "Cache-Control": "private, no-store",
        },
    )


# --- the public page ----------------------------------------------------------------------


def _named(request: Request, token: str) -> tuple[UUID, UUID]:
    found = tokens.read(_settings(request).payment_link_token_key, token)
    if found is None:
        raise not_found("payment link")
    return found


@public_router.get("/{token}", response_model=PublicLinkOut)
async def read_payment_page(token: Token, request: Request, maker: Maker) -> Any:
    """What a link's page shows: who is paid, how much and the UPI address. Changes
    nothing. 404 for a link that is not ours."""
    org_id, link_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        return await service.public(session, link_id)


@public_router.post("/{token}/opened", status_code=204)
async def count_payment_page_open(token: Token, request: Request, maker: Maker) -> Response:
    """Counts one open of the page (the page calls it from the browser, so link previews
    and scanners that do not run scripts are not counted). 404 for a link that is not ours
    or is archived."""
    org_id, link_id = _named(request, token)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        if not await service.opened(session, org_id, link_id, now=datetime.now(UTC)):
            raise not_found("payment link")
    return Response(status_code=204)
