"""A brand's payee and its tracked payment links (backlog EP.1).

- An owner (``payments.manage``) sets where the brand's UPI payments go. Changing it
  changes every link's page at once, so the change is audited with the old and new UPI ID.
  A UPI QR code already printed keeps the UPI ID it was made with: after a change, the page
  says which links were made before it so their posters can be reprinted.
- A person with ``planning.write`` makes a link: a name, where it is used, a fixed amount
  or none, a note and a campaign. It gets a code of eight characters without look-alikes,
  which is written into each payment's note. Its terms never change; it is archived.
- The public page reads a link by its signed token and counts each open per day. Public
  addresses answer only while the organization is active (``serving``).
"""

import secrets as random
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.paylinks import upi
from mos.paylinks.models import (
    CODE_LENGTH,
    MAX_NAME,
    PaymentLink,
    PaymentLinkOpenDay,
    PaymentPayee,
)
from mos.tenancy.models import Brand, Organization

ALPHABET: Final = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
Placement = Literal["whatsapp", "instagram", "facebook", "email", "website", "poster", "other"]
Status = Literal["active", "archived"]


class PayeeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upi_id: str = Field(min_length=3, max_length=upi.MAX_UPI_ID, description="name@bank")
    payee_name: str = Field(
        min_length=1, max_length=upi.MAX_PAYEE_NAME, description="The name payers see."
    )
    merchant: bool = Field(
        default=False,
        description="True for a business UPI ID from a bank or payment provider.",
    )


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=MAX_NAME)
    placement: Placement
    amount_minor: int | None = Field(
        default=None,
        ge=upi.MIN_AMOUNT_MINOR,
        le=upi.MAX_AMOUNT_MINOR,
        description="Paise; leave out to let the payer type the amount.",
    )
    note: str | None = Field(default=None, max_length=upi.MAX_NOTE)
    campaign_id: UUID | None = None


@dataclass(frozen=True)
class PublicLink:
    """What the public page shows. Not the link's name: the form tells the team only they
    see it."""

    brand: str
    active: bool
    payee_name: str
    upi_id: str
    amount_minor: int | None
    currency: str
    note: str | None
    code: str
    upi_uri: str


def new_code() -> str:
    return "".join(random.choice(ALPHABET) for _ in range(CODE_LENGTH))


def _invalid(field: str, exc: Exception) -> ProblemError:
    return ProblemError(422, f"invalid_{field}", str(exc))


# --- payee ----------------------------------------------------------------------------------


async def payee(session: AsyncSession, brand_id: UUID) -> PaymentPayee | None:
    found: PaymentPayee | None = await session.scalar(
        select(PaymentPayee).where(PaymentPayee.brand_id == brand_id)
    )
    return found


async def set_payee(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: PayeeIn
) -> PaymentPayee:
    try:
        upi_id = upi.upi_id(body.upi_id)
    except upi.UpiError as exc:
        raise _invalid("upi_id", exc) from None
    try:
        name = upi.words(body.payee_name, upi.MAX_PAYEE_NAME)
    except upi.UpiError as exc:
        raise _invalid("payee_name", exc) from None
    row = await session.scalar(
        select(PaymentPayee).where(PaymentPayee.brand_id == brand_id).with_for_update()
    )
    before = None if row is None else row.upi_id
    if row is None:
        row = PaymentPayee(organization_id=ctx.org_id, brand_id=brand_id)
        session.add(row)
    elif (row.upi_id, row.payee_name, row.merchant) == (upi_id, name, body.merchant):
        return row
    row.upi_id, row.payee_name, row.merchant = upi_id, name, body.merchant
    row.updated_by = ctx.user_id
    row.updated_at = func.now()
    await session.flush()
    await audit.record(
        session,
        ctx,
        "payment_payee.set",
        "payment_payee",
        row.id,
        {
            "brand_id": str(brand_id),
            "upi_id": upi_id,
            "previous_upi_id": before,
            "payee_name": name,
            "merchant": body.merchant,
        },
    )
    await session.refresh(row)
    return row


# --- links ----------------------------------------------------------------------------------


def upi_uri(link: PaymentLink, to: PaymentPayee) -> str:
    return upi.uri(
        payee_upi_id=to.upi_id,
        payee_name=to.payee_name,
        code=link.code,
        amount_minor=link.amount_minor,
        note=link.note,
        merchant=to.merchant,
    )


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: LinkIn
) -> PaymentLink:
    if await payee(session, brand_id) is None:
        raise ProblemError(
            409, "payee_required", "an owner sets the brand's UPI ID before links are made"
        )
    try:
        name = upi.words(body.name, MAX_NAME)
        note = None if body.note is None or not body.note.strip() else upi.words(body.note, 40)
    except upi.UpiError as exc:
        raise _invalid("text", exc) from None
    for _ in range(5):
        row = PaymentLink(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            code=new_code(),
            name=name,
            placement=body.placement,
            amount_minor=body.amount_minor,
            currency=upi.CURRENCY,
            note=note,
            campaign_id=body.campaign_id,
            status="active",
            created_by=ctx.user_id,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError as exc:
            if "campaign" in str(exc.orig):
                raise ProblemError(
                    422, "unknown_campaign", "the brand has no campaign with this id"
                ) from None
            continue  # the code was taken: draw another
        await audit.record(
            session,
            ctx,
            "payment_link.created",
            "payment_link",
            row.id,
            {
                "brand_id": str(brand_id),
                "code": row.code,
                "placement": row.placement,
                "amount_minor": row.amount_minor,
                "campaign_id": None if row.campaign_id is None else str(row.campaign_id),
            },
        )
        await session.refresh(row)
        return row
    raise ProblemError(503, "code_unavailable", "no free code was found; try again")


async def listed(
    session: AsyncSession, brand_id: UUID, *, status: Status | None, limit: int, offset: int
) -> list[PaymentLink]:
    stmt = select(PaymentLink).where(PaymentLink.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(PaymentLink.status == status)
    rows = await session.scalars(
        stmt.order_by(PaymentLink.created_at.desc(), PaymentLink.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def get(session: AsyncSession, brand_id: UUID, link_id: UUID) -> PaymentLink:
    row: PaymentLink | None = await session.scalar(
        select(PaymentLink).where(PaymentLink.brand_id == brand_id, PaymentLink.id == link_id)
    )
    if row is None:
        raise not_found("payment link")
    return row


async def by_ids(session: AsyncSession, brand_id: UUID, ids: list[UUID]) -> list[PaymentLink]:
    if not ids:
        return []
    rows = await session.scalars(
        select(PaymentLink).where(PaymentLink.brand_id == brand_id, PaymentLink.id.in_(ids))
    )
    return list(rows)


async def archive(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, link_id: UUID, *, now: datetime
) -> PaymentLink:
    """Stops the link's page offering payment. A printed UPI QR code still opens the payer's
    UPI app (it holds the payment address itself); again changes nothing."""
    row = await session.scalar(
        select(PaymentLink)
        .where(PaymentLink.brand_id == brand_id, PaymentLink.id == link_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("payment link")
    if row.status == "archived":
        return row
    row.status, row.archived_at, row.archived_by = "archived", now, ctx.user_id
    row.updated_at = func.now()
    await session.flush()
    await audit.record(
        session,
        ctx,
        "payment_link.archived",
        "payment_link",
        row.id,
        {"brand_id": str(brand_id), "code": row.code},
    )
    await session.refresh(row)
    return row


async def opens(session: AsyncSession, brand_id: UUID, link_ids: list[UUID]) -> dict[UUID, int]:
    """Page opens per link, all days; a link never opened is absent."""
    if not link_ids:
        return {}
    rows = await session.execute(
        select(PaymentLinkOpenDay.link_id, func.sum(PaymentLinkOpenDay.opens))
        .where(PaymentLinkOpenDay.brand_id == brand_id, PaymentLinkOpenDay.link_id.in_(link_ids))
        .group_by(PaymentLinkOpenDay.link_id)
    )
    return {link_id: int(total) for link_id, total in rows}


# --- the public page ------------------------------------------------------------------------


async def serving(session: AsyncSession, org_id: UUID) -> bool:
    """Whether an organization's public addresses (payment pages, QR codes, tracked links,
    link pages, short addresses) answer at all: only while it is active. A suspended,
    deletion-pending or deleted organization's addresses answer 404 like an unknown one, so
    the platform's suspension also stops payments to it and redirects through it. The
    session is the organization's own (RLS shows it only its own row)."""
    status = await session.scalar(select(Organization.status).where(Organization.id == org_id))
    return status == "active"


async def public(session: AsyncSession, link_id: UUID) -> PublicLink:
    """What the page shows for a link (the session is its organization's). An archived link
    is shown as no longer taking payments, without the payment address."""
    link = await session.scalar(select(PaymentLink).where(PaymentLink.id == link_id))
    if link is None:
        raise not_found("payment link")
    to = await payee(session, link.brand_id)
    brand = await session.scalar(select(Brand.name).where(Brand.id == link.brand_id))
    if to is None or brand is None:  # pragma: no cover - a link needs both to exist
        raise not_found("payment link")
    active = link.status == "active"
    return PublicLink(
        brand=brand,
        active=active,
        payee_name=to.payee_name,
        upi_id=to.upi_id if active else "",
        amount_minor=link.amount_minor,
        currency=link.currency,
        note=link.note,
        code=link.code,
        upi_uri=upi_uri(link, to) if active else "",
    )


async def opened(
    session: AsyncSession, org_id: UUID, link_id: UUID, *, now: datetime, count: bool = True
) -> bool:
    """Counts one open of an active link's page; False for an archived or unknown link.
    ``count=False`` (over the public request limit) counts nothing."""
    link = await session.scalar(
        select(PaymentLink).where(PaymentLink.id == link_id, PaymentLink.status == "active")
    )
    if link is None:
        return False
    if not count:
        return True
    await session.execute(
        insert(PaymentLinkOpenDay)
        .values(
            organization_id=org_id,
            brand_id=link.brand_id,
            link_id=link.id,
            day=now.date(),
            opens=1,
        )
        .on_conflict_do_update(
            index_elements=["link_id", "day"], set_={"opens": PaymentLinkOpenDay.opens + 1}
        )
    )
    return True
