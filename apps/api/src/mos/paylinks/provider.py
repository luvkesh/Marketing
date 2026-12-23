"""Payments counted by themselves: what a brand's own Razorpay account tells us
(backlog P.1.4, first part).

The business adds a webhook in its Razorpay account that points at our address for the
brand, with a secret we make and show once (kept sealed, ``payment_webhook_key``; a new one
replaces it and the old one keeps working for a day, since Razorpay signs retries of older
events with the old secret). It makes a QR code there for a link and enters the QR code's
id on the link. From then on every ``qr_code.credited`` event with a good signature is a
payment on that link, counted exactly like one a person records: the same order, the same
totals, once per bank reference. A person who already recorded the same payment by hand
wins and it is not counted twice.

Each event is stored once by Razorpay's event id with what happened to it. An event whose
signature is wrong is refused and nothing is stored. Nothing here calls Razorpay.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import customers
from mos.connectors.razorpay import events
from mos.contacts import addresses
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.paylinks import payments, upi
from mos.paylinks.models import PaymentLink, PaymentProviderEvent
from mos.vault import secrets

PURPOSE: Final = "payment_webhook_key"
PROVIDER: Final = "razorpay"
GRACE: Final = timedelta(hours=24)
EVENTS: Final = (events.CREDITED,)
_QR_ID = re.compile(r"^qr_[A-Za-z0-9]{6,36}$")
_EVENT_ID = re.compile(r"^[\x21-\x7e]{1,64}$")
_NOT_ALNUM = re.compile(r"[^A-Z0-9]")


@dataclass(frozen=True)
class Issued:
    key: secrets.SecretStatus
    secret: str
    replaced: secrets.SecretStatus | None


async def issue(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    *,
    now: datetime,
) -> Issued:
    key, replaced, value = await secrets.issue(
        session, ctx, keyring, PURPOSE, brand_id=brand_id, now=now, grace=GRACE
    )
    return Issued(key, secrets.shown_hex(value), replaced)


async def active(session: AsyncSession, brand_id: UUID) -> secrets.SecretStatus | None:
    return next(
        (k for k in await secrets.listed(session, PURPOSE, brand_id) if k.status == "active"),
        None,
    )


async def last_event(session: AsyncSession, brand_id: UUID) -> PaymentProviderEvent | None:
    found: PaymentProviderEvent | None = await session.scalar(
        select(PaymentProviderEvent)
        .where(PaymentProviderEvent.brand_id == brand_id)
        .order_by(PaymentProviderEvent.received_at.desc(), PaymentProviderEvent.id.desc())
        .limit(1)
    )
    return found


async def set_qr(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, link_id: UUID, qr_id: str | None
) -> PaymentLink:
    """Names (or, with None, forgets) the Razorpay QR code whose payments count on a link.
    409 ``qr_taken`` when another link of the organization has it."""
    link: PaymentLink | None = await session.scalar(
        select(PaymentLink)
        .where(PaymentLink.brand_id == brand_id, PaymentLink.id == link_id)
        .with_for_update()
    )
    if link is None:
        raise not_found("payment link")
    value = qr_id.strip() if qr_id is not None else None
    if value is not None and not _QR_ID.fullmatch(value):
        raise ProblemError(
            422, "invalid_qr_id", "a Razorpay QR code id starts with qr_ then letters and digits"
        )
    if value == link.razorpay_qr_id:
        return link
    if value is not None:
        other = await session.scalar(
            select(PaymentLink.id).where(PaymentLink.razorpay_qr_id == value)
        )
        if other is not None:
            raise ProblemError(409, "qr_taken", "another link already has this QR code")
    previous, link.razorpay_qr_id = link.razorpay_qr_id, value
    await session.flush()
    await audit.record(
        session,
        ctx,
        "payment_link.provider_qr_set",
        "payment_link",
        link.id,
        {
            "brand_id": str(brand_id),
            "provider": PROVIDER,
            "qr_id": value,
            "previous_qr_id": previous,
        },
    )
    await session.refresh(link)
    return link


async def signed(
    session: AsyncSession,
    keyring: secrets.Keyring,
    brand_id: UUID,
    body: bytes,
    signature: str,
    *,
    now: datetime,
) -> bool:
    """Whether the body was signed with one of the brand's usable webhook secrets. The
    vault checks it: the secret is never read here."""
    found = await secrets.signed_by_brand_key(
        session, keyring, PURPOSE, brand_id, body, signature, now=now
    )
    return found is not None


@dataclass(frozen=True)
class Outcome:
    outcome: str
    detail: str | None = None
    payment_id: UUID | None = None
    # The event id was seen before: nothing was done this time.
    repeated: bool = False


def _reference(credited: events.Credited) -> str:
    """The bank's reference when Razorpay gave one (so a payment a person also records by
    its UTR is one payment), else Razorpay's own payment id."""
    for candidate in (credited.rrn or "", credited.payment_id):
        text = _NOT_ALNUM.sub("", candidate.upper())[:40]
        if len(text) >= 6:
            return text
    return ""


def _payer(credited: events.Credited) -> customers.CustomerIn | None:
    """The payer as Razorpay names them, only the parts we can read: a payment is never
    refused for an odd email address or phone number."""
    email = credited.email
    phone = credited.contact
    try:
        if email is not None:
            addresses.email(email)
    except addresses.AddressError:
        email = None
    try:
        if phone is not None:
            addresses.phone(phone)
    except addresses.AddressError:
        phone = None
    if email is None and phone is None:
        return None
    return customers.CustomerIn(email=email, phone=phone)


async def _decide(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    event: events.Event,
    *,
    now: datetime,
) -> Outcome:
    if event.name not in EVENTS:
        return Outcome("ignored", "not an event we count")
    credited = event.credited
    if credited is None:
        return Outcome("refused", event.problem)
    if not credited.captured:
        return Outcome("ignored", "the payment is not captured")
    if credited.currency != upi.CURRENCY:
        return Outcome("refused", "the payment is not in rupees")
    if not upi.MIN_AMOUNT_MINOR <= credited.amount_minor <= upi.MAX_AMOUNT_MINOR:
        return Outcome("refused", "the amount is outside what a link can take")
    if len(credited.payment_id) > 40:
        return Outcome("refused", "the payment's id is too long")
    link: PaymentLink | None = await session.scalar(
        select(PaymentLink)
        .where(PaymentLink.brand_id == brand_id, PaymentLink.razorpay_qr_id == credited.qr_id)
        .with_for_update()
    )
    if link is None:
        return Outcome("unmatched", f"no link has the QR code {credited.qr_id[:60]}")
    reference = _reference(credited)
    if not reference:
        return Outcome("refused", "the payment has no usable reference")
    # Any payment with the reference, an undone one too: a person undid it on purpose, and
    # only a person records it again.
    if await payments.reference_known(session, brand_id, reference):
        return Outcome("already_counted", f"reference {reference} is already counted")
    try:
        async with session.begin_nested():
            row = await payments.count(
                session,
                ctx,
                keyring,
                link,
                payments.Paid(
                    credited.amount_minor,
                    credited.paid_at,
                    reference,
                    source=PROVIDER,
                    provider_payment_id=credited.payment_id,
                    customer=_payer(credited),
                ),
                now=now,
            )
    except ProblemError as refused:
        return Outcome("refused", refused.title[:200])
    return Outcome("counted", None, row.id)


async def receive(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    event_id: str,
    event: events.Event,
    *,
    now: datetime,
) -> Outcome:
    """Handles one signed event, once: a repeat of an event id changes nothing."""
    if not _EVENT_ID.fullmatch(event_id):
        raise ProblemError(422, "invalid_event_id", "the event has no usable id")
    made = await session.scalar(
        insert(PaymentProviderEvent)
        .values(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            provider=PROVIDER,
            event_id=event_id,
            event=event.name[:64],
            outcome="ignored",
            received_at=now,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "provider", "event_id"])
        .returning(PaymentProviderEvent.id)
    )
    if made is None:
        seen: PaymentProviderEvent | None = await session.scalar(
            select(PaymentProviderEvent).where(
                PaymentProviderEvent.provider == PROVIDER,
                PaymentProviderEvent.event_id == event_id,
            )
        )
        if seen is None:  # pragma: no cover - the unique index said it exists
            raise ProblemError(409, "event_in_progress", "try again")
        return Outcome(seen.outcome, seen.detail, seen.payment_id, repeated=True)
    outcome = await _decide(session, ctx, keyring, brand_id, event, now=now)
    await session.execute(
        update(PaymentProviderEvent)
        .where(PaymentProviderEvent.id == made)
        .values(outcome=outcome.outcome, detail=outcome.detail, payment_id=outcome.payment_id)
    )
    return outcome
