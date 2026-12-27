"""UPI payment addresses (``upi://pay?...``), as NPCI's UPI Linking Specifications define
them (version 1.6, November 2017; see ``README.md`` for what was read and when).

Only parameters the specification names are written:

- ``pa`` the payee's UPI ID and ``pn`` the payee's name (both mandatory);
- ``am`` the amount as a decimal, when the link has a fixed one ("If 'am' is not present
  then field is editable": the payer types it);
- ``cu`` the currency, ``INR`` (the only one the specification supports);
- ``tn`` a short note: the link's code, then the brand's own words;
- ``tr`` the transaction reference, the link's code, only for a merchant UPI ID (the
  specification makes it mandatory for merchant transactions; for a personal UPI ID it is
  left out).

Spaces are written ``%20``, as the specification asks. We do not sign addresses (``sign``
needs the payee's key at their bank or provider), so a UPI app may tell the payer that
the source could not be verified, as the specification says it should for an address
without a signature.
"""

import re
from typing import Final
from urllib.parse import quote

CURRENCY: Final = "INR"
MAX_UPI_ID: Final = 255
MAX_PAYEE_NAME: Final = 99
MAX_NOTE: Final = 40
# Paise. A UPI app or bank may refuse less than the link asks for or cap it lower; we do
# not guess those limits.
MIN_AMOUNT_MINOR: Final = 100
MAX_AMOUNT_MINOR: Final = 10**11
UPI_ID: Final = r"^[a-z0-9][a-z0-9._-]*@[a-z][a-z0-9]*$"
_UPI_ID = re.compile(UPI_ID)


class UpiError(ValueError):
    pass


def upi_id(value: str) -> str:
    """A UPI ID in lower case (``name@bank``); ``UpiError`` when it is not one."""
    text = value.strip().lower()
    if len(text) > MAX_UPI_ID or not _UPI_ID.fullmatch(text):
        raise UpiError("a UPI ID looks like name@bank")
    return text


# Joiners hold Indic letters (क्‍ष) and emoji sequences (👨‍👩‍👧) together, and tag characters
# make subdivision flags. They are format characters, which ``str.isprintable`` refuses.
_JOINERS: Final = frozenset("\u200c\u200d")


def _printable(char: str) -> bool:
    return char.isprintable() or char in _JOINERS or 0xE0020 <= ord(char) <= 0xE007F


def words(value: str, limit: int) -> str:
    """Printable text with single spaces; ``UpiError`` when empty, too long or unusable."""
    text = " ".join(value.split())
    if not text:
        raise UpiError("this can't be empty")
    if len(text) > limit:
        raise UpiError(f"this can be up to {limit} characters")
    if not all(_printable(c) for c in text):
        raise UpiError("this has a hidden character that can't be used; remove it and try again")
    return text


def amount(minor: int) -> str:
    """Paise as the decimal rupees UPI expects (1250 -> ``12.50``)."""
    if isinstance(minor, bool) or not MIN_AMOUNT_MINOR <= minor <= MAX_AMOUNT_MINOR:
        raise UpiError("an amount is between 1 rupee and 100 crore rupees, in paise")
    return f"{minor // 100}.{minor % 100:02d}"


def _q(value: str) -> str:
    return quote(value, safe="@.-_")


def uri(
    *,
    payee_upi_id: str,
    payee_name: str,
    code: str,
    amount_minor: int | None,
    note: str | None,
    merchant: bool,
) -> str:
    """The address a UPI app opens, or a UPI QR code holds, for one link."""
    parts = [("pa", upi_id(payee_upi_id)), ("pn", words(payee_name, MAX_PAYEE_NAME))]
    if merchant:
        parts.append(("tr", code))
    parts.append(("tn", code if not note else f"{code} {words(note, MAX_NOTE)}"))
    if amount_minor is not None:
        parts.append(("am", amount(amount_minor)))
    parts.append(("cu", CURRENCY))
    return "upi://pay?" + "&".join(f"{k}={_q(v)}" for k, v in parts)
