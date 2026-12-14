"""Unsubscribe links (backlog 6.5.3; the endpoint that takes them is 6.5.4).

Every message carries a link of its own: a token that names the organization and the
message, signed with a key kept for this alone (``Settings.unsubscribe_token_key``). It
stays valid as long as the message exists, because people unsubscribe from old email too;
it grants nothing but taking that address off the brand's email.

The link is the web app's page (``Settings.unsubscribe_url``): ``<url>/<token>`` shows a
confirmation button for people, and ``<url>/<token>/one-click`` takes the one-click POST
that mail clients send (RFC 8058), which ``List-Unsubscribe`` names.
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from typing import Final
from uuid import UUID

PURPOSE: Final = b"mos-unsubscribe-v1"
ONE_CLICK: Final = "List-Unsubscribe=One-Click"


@dataclass(frozen=True)
class MailConfig:
    """What building messages needs: where unsubscribe links point and their key."""

    unsubscribe_url: str
    unsubscribe_key: bytes


@dataclass(frozen=True)
class Links:
    page: str
    one_click: str

    def headers(self) -> dict[str, str]:
        return {"List-Unsubscribe": f"<{self.one_click}>", "List-Unsubscribe-Post": ONE_CLICK}


def _sign(key: bytes, body: bytes) -> bytes:
    return hmac.new(key, PURPOSE + body, hashlib.sha256).digest()


def token(key: bytes, org_id: UUID, message_id: UUID) -> str:
    body = org_id.bytes + message_id.bytes
    return base64.urlsafe_b64encode(body + _sign(key, body)).rstrip(b"=").decode()


def read(key: bytes, value: str) -> tuple[UUID, UUID] | None:
    """The organization and message a token names, or None when it is not ours."""
    if not 0 < len(value) <= 100:
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        return None
    if len(raw) != 64:
        return None
    body, signature = raw[:32], raw[32:]
    if not hmac.compare_digest(_sign(key, body), signature):
        return None
    return UUID(bytes=body[:16]), UUID(bytes=body[16:])


def links(config: MailConfig, org_id: UUID, message_id: UUID) -> Links:
    base = config.unsubscribe_url.rstrip("/")
    value = token(config.unsubscribe_key, org_id, message_id)
    return Links(page=f"{base}/{value}", one_click=f"{base}/{value}/one-click")
