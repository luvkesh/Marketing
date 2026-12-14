"""Email addresses and phone numbers in one form, and the keyed hashes that find them.

An email address is kept lower-case (providers treat it so in practice) and must be a
plain address: no display name, comments or quoted parts. A phone number is kept in E.164
(``+`` and 7 to 15 digits); a number without a country code takes the default one given
(India's, 91, unless the caller says otherwise) when it has 10 digits.

Hashes are HMAC-SHA256 under ``MOS_CONTACT_HASH_KEY`` of the organization, the kind of
address and the address, so the same address hashes differently in two organizations.
"""

import hashlib
import hmac
import re
from typing import Literal
from uuid import UUID

from mos.core.config import get_settings
from mos.core.errors import ProblemError

Kind = Literal["email", "phone"]
MAX_EMAIL = 254
_LOCAL = re.compile(r"^[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
_PHONE_SEPARATORS = re.compile(r"[\s\-.()/]")
CALLING_CODE = re.compile(r"^[1-9][0-9]{0,2}$")


class AddressError(ValueError):
    """Why an address was refused, in words a person can act on."""


def email(value: str) -> str:
    text = value.strip().lower()
    if not text or len(text) > MAX_EMAIL:
        raise AddressError(f"an email address has 3 to {MAX_EMAIL} characters")
    local, at, domain = text.rpartition("@")
    if not at or not local or len(local) > 64 or not _LOCAL.fullmatch(local):
        raise AddressError("that is not a plain email address")
    try:
        domain = domain.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError:
        raise AddressError("that email address has a domain that cannot be read") from None
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or not all(_LABEL.fullmatch(label) for label in labels)
        or not _TLD.fullmatch(labels[-1])
    ):
        raise AddressError("that email address has a domain that cannot be read")
    return f"{local}@{domain}"


def phone(value: str, default_calling_code: str = "91") -> str:
    if not CALLING_CODE.fullmatch(default_calling_code):
        raise AddressError("a calling code has 1 to 3 digits and does not start with 0")
    text = _PHONE_SEPARATORS.sub("", value.strip())
    if text.startswith("00"):
        text = "+" + text[2:]
    if text.startswith("+"):
        digits = text[1:]
    else:
        national = text.lstrip("0")
        if len(national) == 10 and national.isdigit():
            digits = default_calling_code + national
        elif (
            national.isdigit()
            and national.startswith(default_calling_code)
            and len(national) == len(default_calling_code) + 10
        ):
            digits = national
        else:
            raise AddressError("give the phone number with its country code, like +91 98…")
    if not digits.isdigit() or not 7 <= len(digits) <= 15 or digits.startswith("0"):
        raise AddressError("a phone number has a country code and 7 to 15 digits in all")
    return f"+{digits}"


def address_hash(organization_id: UUID, kind: Kind, address: str) -> str:
    """The keyed hash of an address already in its one form (``email`` or ``phone``)."""
    key = get_settings().contact_hash_secret
    message = f"{organization_id}\n{kind}\n{address}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def parse(kind: Kind, value: str, default_calling_code: str = "91") -> str:
    """``email`` or ``phone`` for a request: a refused address is a 422 naming the field."""
    try:
        return email(value) if kind == "email" else phone(value, default_calling_code)
    except AddressError as exc:
        raise ProblemError(422, f"invalid_{kind}", str(exc)) from None
