"""The token in a link's public page address (``<pay page>/<token>``).

It names the organization and the link and is signed with a key kept for this alone
(``Settings.payment_link_token_key``), so the public page can find the link without any
table that spans organizations. It grants nothing but reading what the page shows (who is
paid, how much, the note) and counting that the page was opened. It stays valid for as
long as the link exists: printed posters are scanned for years.
"""

import base64
import hashlib
import hmac
from typing import Final
from uuid import UUID

PURPOSE: Final = b"mos-payment-link-v1"
SIGNATURE_BYTES: Final = 16
LENGTH: Final = 64


HOOK_PURPOSE: Final = b"mos-payment-hook-v1"
GO_PURPOSE: Final = b"mos-tracked-link-v1"
BIO_PURPOSE: Final = b"mos-bio-page-v1"
# A quiz's public page, and one finished quiz on it (to leave details for), Quiz Hook.
QUIZ_PURPOSE: Final = b"mos-quiz-v1"
QUIZ_ANSWER_PURPOSE: Final = b"mos-quiz-answer-v1"
# A giveaway's public record (Lucky Draw).
DRAW_PURPOSE: Final = b"mos-giveaway-draw-v1"
WALL_PURPOSE: Final = b"mos-praise-wall-v1"
# A lead's booking page (Lead Hunter): names the organization and the lead.
BOOK_PURPOSE: Final = b"mos-lead-booking-v1"


def _sign(key: bytes, body: bytes, purpose: bytes = PURPOSE) -> bytes:
    return hmac.new(key, purpose + body, hashlib.sha256).digest()[:SIGNATURE_BYTES]


def token(key: bytes, org_id: UUID, link_id: UUID, purpose: bytes = PURPOSE) -> str:
    """A token naming an organization and one thing in it (a payment link by default; a
    tracked link with ``GO_PURPOSE``; a brand's link page with ``BIO_PURPOSE``). A token
    made for one purpose is not read for another."""
    body = org_id.bytes + link_id.bytes
    return base64.urlsafe_b64encode(body + _sign(key, body, purpose)).decode()


def hook_token(key: bytes, org_id: UUID, brand_id: UUID) -> str:
    """The token in a brand's payment webhook address. It names the organization and the
    brand and proves nothing else: each webhook is checked by its own signature."""
    body = org_id.bytes + brand_id.bytes
    return base64.urlsafe_b64encode(body + _sign(key, body, HOOK_PURPOSE)).decode()


def read_hook(key: bytes, value: str) -> tuple[UUID, UUID] | None:
    """The organization and brand a webhook address names, or None when it is not ours."""
    return read(key, value, HOOK_PURPOSE)


def read(key: bytes, value: str, purpose: bytes = PURPOSE) -> tuple[UUID, UUID] | None:
    """The organization and link a token names, or None when it is not ours."""
    if len(value) != LENGTH:
        return None
    try:
        raw = base64.b64decode(value, altchars=b"-_", validate=True)
    except ValueError:
        return None
    body, signature = raw[:32], raw[32:]
    if not hmac.compare_digest(_sign(key, body, purpose), signature):
        return None
    return UUID(bytes=body[:16]), UUID(bytes=body[16:])
