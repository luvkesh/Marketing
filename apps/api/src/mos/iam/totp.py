"""Time-based one-time codes (RFC 6238 over RFC 4226), as authenticator apps make them.

Used only while a person turns on two-step sign-in (mos.iam.two_step): the API makes the
secret, checks the first code here, and only then hands the secret to the sign-in provider,
so a half-finished setup never leaves a factor behind that the person cannot answer.
SHA-1, six digits and 30-second steps are what every authenticator app reads from an
``otpauth://`` link without extra parameters (Key Uri Format).
"""

import base64
import hashlib
import hmac
import secrets
import struct
from typing import Final
from urllib.parse import quote, urlencode

STEP_SECONDS: Final = 30
DIGITS: Final = 6
# One step either side: phones and servers rarely agree to the second (RFC 6238 §5.2).
WINDOW: Final = 1
SECRET_BYTES: Final = 20  # 160 bits, the HMAC-SHA1 block's natural key length (RFC 4226 §4)


def new_secret() -> str:
    """A random base32 secret without padding, as authenticator apps expect it."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    padded = secret.upper() + "=" * (-len(secret) % 8)
    return base64.b32decode(padded)


def code_at(secret: str, at: float) -> str:
    counter = int(at // STEP_SECONDS)
    digest = hmac.new(_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def verify(secret: str, code: str, at: float) -> bool:
    """True when ``code`` is the code for ``at`` or one step either side."""
    code = code.strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return False
    return any(
        hmac.compare_digest(code_at(secret, at + step * STEP_SECONDS), code)
        for step in range(-WINDOW, WINDOW + 1)
    )


def otpauth_uri(secret: str, issuer: str, account: str) -> str:
    """The link a QR code carries: ``otpauth://totp/Issuer:account?secret=…&issuer=…``."""
    label = quote(f"{issuer}:{account}", safe=":@")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret, "issuer": issuer})
