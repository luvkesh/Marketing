"""Signed server-to-server requests (backlog 7.6.1).

A brand's systems send orders and conversions with three headers:

- ``X-MOS-Key-Id``: the ingestion key's id (shown with the key);
- ``X-MOS-Timestamp``: the time of sending, in whole seconds since 1970 (UTC);
- ``X-MOS-Signature``: ``v1=`` and the lower-case hex HMAC-SHA256, keyed with the secret
  exactly as shown when the key was issued, of
  ``<timestamp>.<METHOD>.<path>.`` followed by the raw request body.

A request older or newer than ``WINDOW`` (five minutes) is refused, so a captured request
cannot be sent again later; within the window a replay changes nothing, because every
item is counted once by its external id. Signatures are compared in constant time, and a
refusal never says which part was wrong.
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

WINDOW: Final = timedelta(minutes=5)
PREFIX: Final = "mos_ik_"
KEY_ID_HEADER: Final = "X-MOS-Key-Id"
TIMESTAMP_HEADER: Final = "X-MOS-Timestamp"
SIGNATURE_HEADER: Final = "X-MOS-Signature"


def shown(key: bytes) -> str:
    """The secret as the owner sees it once, and as the sender keys its HMAC with."""
    return PREFIX + base64.urlsafe_b64encode(key).rstrip(b"=").decode()


def message(timestamp: str, method: str, path: str, body: bytes) -> bytes:
    return f"{timestamp}.{method.upper()}.{path}.".encode() + body


def sign(secret: str, timestamp: str, method: str, path: str, body: bytes) -> str:
    """What a sender puts in ``X-MOS-Signature`` (also used by tests and the docs' example)."""
    mac = hmac.new(secret.encode(), message(timestamp, method, path, body), hashlib.sha256)
    return "v1=" + mac.hexdigest()


@dataclass(frozen=True)
class Claimed:
    key_id: UUID
    timestamp: str
    signature: str


def claimed(key_id: str | None, timestamp: str | None, signature: str | None) -> Claimed | None:
    """The headers, when present and well formed; None otherwise."""
    if not key_id or not timestamp or not signature:
        return None
    try:
        parsed = UUID(key_id.strip())
    except ValueError:
        return None
    stamp = timestamp.strip()
    if not stamp.isdigit() or len(stamp) > 12:
        return None
    value = signature.strip()
    if not value.startswith("v1=") or len(value) != 67:
        return None
    return Claimed(parsed, stamp, value)


def fresh(timestamp: str, now: datetime) -> bool:
    sent = datetime.fromtimestamp(int(timestamp), UTC)
    return abs(now - sent) <= WINDOW


def valid(key: bytes, found: Claimed, method: str, path: str, body: bytes) -> bool:
    expected = sign(shown(key), found.timestamp, method, path, body)
    return hmac.compare_digest(expected, found.signature.lower())
