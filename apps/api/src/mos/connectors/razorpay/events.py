"""Razorpay webhooks: the signature check and the one event we count.

Razorpay signs the raw request body with the webhook's secret (HMAC-SHA256, hex) and sends
it in ``X-Razorpay-Signature``; the body must be checked as received, never parsed and
written out again. ``x-razorpay-event-id`` is unique per event and the same event can
arrive more than once, in any order (README.md has the links).

``qr_code.credited`` says a payment arrived on one of the account's QR codes. The payment
counts when it is captured and in rupees; its bank reference is ``acquirer_data.rrn``.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

SIGNATURE_HEADER: Final = "X-Razorpay-Signature"
EVENT_ID_HEADER: Final = "X-Razorpay-Event-Id"
CREDITED: Final = "qr_code.credited"
MAX_BODY: Final = 256 * 1024


def signature(secret: bytes, body: bytes) -> str:
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


def valid(secret: bytes, body: bytes, given: str) -> bool:
    return hmac.compare_digest(signature(secret, body), given.strip().lower())


@dataclass(frozen=True)
class Credited:
    """A payment that arrived on a QR code."""

    qr_id: str
    payment_id: str
    amount_minor: int
    currency: str
    captured: bool
    paid_at: datetime
    # The bank's reference number (RRN), when Razorpay gave one.
    rrn: str | None
    # The payer's email address and phone number (``email``, ``contact``), when given.
    email: str | None = None
    contact: str | None = None


@dataclass(frozen=True)
class Event:
    name: str
    credited: Credited | None
    # Why a ``qr_code.credited`` could not be read (None when it was, or for other events).
    problem: str | None = None


def _entity(payload: Any, key: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    holder = payload.get(key)
    entity = holder.get("entity") if isinstance(holder, dict) else None
    return entity if isinstance(entity, dict) else None


def _whole(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def parse(body: bytes) -> Event | None:
    """The event in a webhook body, or None when the body is not an event at all."""
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("event"), str):
        return None
    name: str = data["event"]
    if name != CREDITED:
        return Event(name, None)
    payment = _entity(data.get("payload"), "payment")
    qr = _entity(data.get("payload"), "qr_code")
    if payment is None or qr is None:
        return Event(name, None, "no payment or QR code in the event")
    qr_id, payment_id = qr.get("id"), payment.get("id")
    amount, created = _whole(payment.get("amount")), _whole(payment.get("created_at"))
    currency = payment.get("currency")
    if (
        not isinstance(qr_id, str)
        or not isinstance(payment_id, str)
        or amount is None
        or created is None
        or not isinstance(currency, str)
    ):
        return Event(name, None, "the payment's id, amount, currency or time is missing")
    acquirer = payment.get("acquirer_data")
    rrn = acquirer.get("rrn") if isinstance(acquirer, dict) else None
    try:
        paid_at = datetime.fromtimestamp(created, UTC)
    except (OverflowError, OSError, ValueError):
        return Event(name, None, "the payment's time is not a time")
    return Event(
        name,
        Credited(
            qr_id=qr_id,
            payment_id=payment_id,
            amount_minor=amount,
            currency=currency,
            captured=payment.get("status") == "captured",
            paid_at=paid_at,
            rrn=str(rrn) if isinstance(rrn, str | int) and not isinstance(rrn, bool) else None,
            email=_text(payment.get("email")),
            contact=_text(payment.get("contact")),
        ),
    )
