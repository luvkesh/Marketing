"""Payments recorded against a payment link (backlog P.1.2).

UPI tells the payer's and the payee's banks about a payment, not us. So a person with
``data.manage`` records each one: the link it came by (its code is in the payment's note),
the amount, when, and the bank's reference number. The reference is unique per brand, so
the same payment entered twice is refused and counts once.

Each payment is stored as a first-party order through ``mos.commerce.ingest`` (source
``paylink``, external id ``paylink:<code>:<reference>``) with one touchpoint: the link's
placement as the source, ``payment_link`` as the medium, the link's campaign when it has
one and the link's code as the content. Sales, attribution and the Money page therefore
count it with every other order, and it is never counted a second way.

A mistake is undone, not deleted: the order gets a full refund with the id ``undone``,
which marks it as never a sale (``mos.commerce.models.counted`` leaves it out of orders,
sales, refunds and customers everywhere), the payment is marked ``undone`` with who, when
and why, and it leaves the link's total.
A link's total is ``None`` until it has a counted payment: unknown is not zero.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import customers, ingest, utm
from mos.commerce.models import UNDONE_REFUND_ID, CustomerOrder
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.paylinks import upi
from mos.paylinks.models import MAX_REFERENCE, PaymentLink, PaymentLinkPayment
from mos.vault import secrets

MEDIUM: Final = "payment_link"
# A payment time is typed to the minute and clocks differ, so one a little before the link
# was made is let through; one long before it (another link's, or a typo in the year) is not.
BEFORE_LINK_SLACK: Final = timedelta(days=1)
_REFERENCE = re.compile(r"^[A-Z0-9]{6,40}$")


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_minor: int = Field(
        ge=upi.MIN_AMOUNT_MINOR, le=upi.MAX_AMOUNT_MINOR, description="Paise."
    )
    paid_at: datetime = Field(description="When it was paid, with a time zone.")
    reference: str = Field(
        min_length=6,
        max_length=MAX_REFERENCE,
        description="The bank's reference number for the payment (UTR), letters and digits.",
    )
    customer_email: str | None = Field(
        default=None,
        max_length=254,
        description="The payer's email address, when known: the order then names them, so "
        "it reaches their contact and counts as a customer.",
    )
    customer_phone: str | None = Field(
        default=None, max_length=40, description="The payer's phone number, when known."
    )


class UndoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=200)


@dataclass(frozen=True)
class Total:
    """A link's counted payments."""

    payments: int
    received_minor: int


def external_id(code: str, reference: str) -> str:
    return f"paylink:{code}:{reference}"


def _reference(value: str) -> str:
    text = "".join(value.split()).upper()
    if not _REFERENCE.fullmatch(text):
        raise ProblemError(
            422, "invalid_reference", "a reference number has 6 to 40 letters and digits"
        )
    return text


def _refused(result: ingest.ItemResult) -> ProblemError:
    return ProblemError(422, result.code or "order_refused", result.detail or "refused")


async def _link(session: AsyncSession, brand_id: UUID, link_id: UUID) -> PaymentLink:
    row: PaymentLink | None = await session.scalar(
        select(PaymentLink)
        .where(PaymentLink.brand_id == brand_id, PaymentLink.id == link_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("payment link")
    return row


@dataclass(frozen=True)
class Paid:
    """One payment to count: by whom it was told to us and what identifies it."""

    amount_minor: int
    paid_at: datetime
    reference: str
    source: str = "manual"
    provider_payment_id: str | None = None
    # The payer, when told (a person recording it, or the provider's event).
    customer: customers.CustomerIn | None = None


async def _with_reference(
    session: AsyncSession, brand_id: UUID, reference: str
) -> PaymentLinkPayment | None:
    row: PaymentLinkPayment | None = await session.scalar(
        select(PaymentLinkPayment)
        .where(PaymentLinkPayment.brand_id == brand_id, PaymentLinkPayment.reference == reference)
        .with_for_update()
    )
    return row


async def reference_known(session: AsyncSession, brand_id: UUID, reference: str) -> bool:
    """True when any payment, counted or undone, has this reference."""
    return await _with_reference(session, brand_id, reference) is not None


async def reference_taken(session: AsyncSession, brand_id: UUID, reference: str) -> bool:
    """True when a payment with this reference counts now. One undone by mistake does not:
    the same payment may be recorded again, corrected (t5-5)."""
    row = await _with_reference(session, brand_id, reference)
    return row is not None and row.status != "undone"


def _order_external_id(code: str, reference: str, again: UUID | None) -> str:
    """The order's id: ``paylink:<code>:<reference>``, and for a payment recorded again
    after an undo a new suffix, since the undone order keeps its own id (it counts nowhere)."""
    first = external_id(code, reference)
    return first if again is None else f"{first}:{again.hex[-12:]}"


async def count(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    link: PaymentLink,
    paid: Paid,
    *,
    now: datetime,
) -> PaymentLinkPayment:
    """Stores one payment on a link as a first-party order and audits it. The caller has
    checked that no counted payment has the reference; an undone one with it is counted
    again with these details (its earlier order stays undone, counted nowhere)."""
    undone = await _with_reference(session, link.brand_id, paid.reference)
    if undone is not None and undone.status != "undone":
        raise ProblemError(
            409, "reference_taken", "a payment with this reference number is already recorded"
        )
    again = None if undone is None else uuid7()
    params: dict[str, str | None] = {
        "utm_source": link.placement,
        "utm_medium": MEDIUM,
        "utm_content": link.code,
    }
    if link.campaign_id is not None:
        params["utm_campaign"] = utm.ref(link.campaign_id)
    received = await ingest.orders(
        session,
        ctx,
        keyring,
        link.brand_id,
        [
            ingest.OrderIn(
                external_id=_order_external_id(link.code, paid.reference, again),
                ordered_at=paid.paid_at,
                currency=upi.CURRENCY,
                value_minor=paid.amount_minor,
                touchpoints=[ingest.TouchpointRaw(paid.paid_at, params)],
                customer=paid.customer,
            )
        ],
        ingest.Received("paylink", "live", imported_by=ctx.user_id),
        now=now,
    )
    result = received.results[0]
    if result.outcome != "created" or result.id is None:
        raise _refused(result)
    if undone is None:
        row = PaymentLinkPayment(
            organization_id=ctx.org_id,
            brand_id=link.brand_id,
            link_id=link.id,
            amount_minor=paid.amount_minor,
            currency=upi.CURRENCY,
            paid_at=paid.paid_at,
            reference=paid.reference,
            source=paid.source,
            status="counted",
            order_id=result.id,
            recorded_by=ctx.user_id,
            provider_payment_id=paid.provider_payment_id,
        )
        session.add(row)
    else:
        # The reference is unique per brand, so the undone row is counted again; what it
        # was and why it was undone stay in the audit trail and on its undone order.
        row = undone
        replaced = {
            "order_id": str(row.order_id),
            "amount_minor": row.amount_minor,
            "paid_at": row.paid_at.isoformat(),
            "undone_reason": row.undone_reason,
        }
        row.link_id, row.amount_minor, row.paid_at = link.id, paid.amount_minor, paid.paid_at
        row.source, row.provider_payment_id = paid.source, paid.provider_payment_id
        row.status, row.order_id, row.recorded_by = "counted", result.id, ctx.user_id
        row.undone_at = row.undone_by = row.undone_reason = None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "payment_link.payment_recorded",
        "payment_link_payment",
        row.id,
        {
            "brand_id": str(link.brand_id),
            "link_id": str(link.id),
            "code": link.code,
            "amount_minor": row.amount_minor,
            "reference": paid.reference,
            "source": paid.source,
            "provider_payment_id": paid.provider_payment_id,
            "order_id": str(result.id),
            "has_customer": paid.customer is not None and paid.customer.given(),
            **({} if undone is None else {"replaces_undone": replaced}),
        },
    )
    await session.refresh(row)
    return row


def _customer(body: PaymentIn) -> customers.CustomerIn | None:
    email = (body.customer_email or "").strip() or None
    phone = (body.customer_phone or "").strip() or None
    if email is None and phone is None:
        return None
    return customers.CustomerIn(email=email, phone=phone)


async def record(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    link_id: UUID,
    body: PaymentIn,
    *,
    now: datetime,
) -> PaymentLinkPayment:
    """Counts one payment on a link (also an archived one: posters outlive their links).
    409 ``reference_taken`` when the brand already has a counted payment with this
    reference; 422 ``before_link`` for a time before the link was made."""
    link = await _link(session, brand_id, link_id)
    reference = _reference(body.reference)
    if body.paid_at.tzinfo is not None and body.paid_at < link.created_at - BEFORE_LINK_SLACK:
        raise ProblemError(
            422,
            "before_link",
            "the payment time is before this link was made, so it did not come by it",
        )
    if await reference_taken(session, brand_id, reference):
        raise ProblemError(
            409, "reference_taken", "a payment with this reference number is already recorded"
        )
    if link.amount_minor is not None and body.amount_minor != link.amount_minor:
        raise ProblemError(
            422, "amount_mismatch", "this link takes a fixed amount; the payment must match it"
        )
    paid = Paid(body.amount_minor, body.paid_at, reference, customer=_customer(body))
    return await count(session, ctx, keyring, link, paid, now=now)


async def undo(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    link_id: UUID,
    payment_id: UUID,
    body: UndoIn,
    *,
    now: datetime,
) -> PaymentLinkPayment:
    """Takes a payment recorded by mistake out of the totals: its order is marked undone
    (a full refund with the id ``undone``), so it is neither a sale nor a refund anywhere.
    Again changes nothing."""
    link = await _link(session, brand_id, link_id)
    row = await session.scalar(
        select(PaymentLinkPayment)
        .where(PaymentLinkPayment.link_id == link.id, PaymentLinkPayment.id == payment_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("payment")
    if row.status == "undone":
        return row
    reason = " ".join(body.reason.split())
    if len(reason) < 3:
        raise ProblemError(422, "reason_required", "say why the payment is undone")
    order = await session.scalar(
        select(CustomerOrder).where(
            CustomerOrder.brand_id == brand_id, CustomerOrder.id == row.order_id
        )
    )
    if order is None:  # pragma: no cover - the order is made with the payment
        raise not_found("payment's order")
    received = await ingest.orders(
        session,
        ctx,
        keyring,
        brand_id,
        [
            ingest.OrderIn(
                external_id=order.external_id,
                ordered_at=row.paid_at,
                currency=row.currency,
                value_minor=row.amount_minor,
                refunds=[ingest.RefundIn(UNDONE_REFUND_ID, row.amount_minor, now)],
                same_customer=True,
            )
        ],
        ingest.Received("paylink", "live", imported_by=ctx.user_id),
        now=now,
    )
    result = received.results[0]
    if result.outcome not in ("updated", "duplicate"):
        raise _refused(result)
    row.status, row.undone_at, row.undone_by, row.undone_reason = "undone", now, ctx.user_id, reason
    await session.flush()
    await audit.record(
        session,
        ctx,
        "payment_link.payment_undone",
        "payment_link_payment",
        row.id,
        {
            "brand_id": str(brand_id),
            "link_id": str(link.id),
            "reference": row.reference,
            "amount_minor": row.amount_minor,
            "reason": reason,
        },
    )
    await session.refresh(row)
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, link_id: UUID, *, limit: int, offset: int
) -> list[PaymentLinkPayment]:
    """A link's payments, newest first (undone ones included, marked)."""
    rows = await session.scalars(
        select(PaymentLinkPayment)
        .where(PaymentLinkPayment.brand_id == brand_id, PaymentLinkPayment.link_id == link_id)
        .order_by(PaymentLinkPayment.paid_at.desc(), PaymentLinkPayment.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def totals(
    session: AsyncSession,
    brand_id: UUID,
    link_ids: list[UUID] | None = None,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[UUID, Total]:
    """Counted payments per link, optionally paid in ``[start, end)``. A link with none is
    absent: the caller says unavailable, never zero."""
    p = PaymentLinkPayment
    stmt = select(p.link_id, func.count(), func.sum(p.amount_minor)).where(
        p.brand_id == brand_id, p.status == "counted"
    )
    if link_ids is not None:
        if not link_ids:
            return {}
        stmt = stmt.where(p.link_id.in_(link_ids))
    if start is not None:
        stmt = stmt.where(p.paid_at >= start)
    if end is not None:
        stmt = stmt.where(p.paid_at < end)
    rows = await session.execute(stmt.group_by(p.link_id))
    return {link_id: Total(int(count), int(total)) for link_id, count, total in rows}
