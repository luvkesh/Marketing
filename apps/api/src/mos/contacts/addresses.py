"""Email addresses and phone numbers in one form, and the keyed hashes that find them.

An email address is kept lower-case (providers treat it so in practice) and must be a
plain address: no display name, comments or quoted parts. A phone number is kept in E.164
(``+`` and 7 to 15 digits); a number without a country code takes the default one given
(the business's country's, see ``calling_code``). For India (91) and the +1 countries the
national number has exactly 10 digits. Elsewhere, with no phone-number library to know each
plan's lengths, a national number has 6 to 13 digits after the trunk ``0`` the country
dials at home (``050 123 4567`` in the UAE is ``+971501234567``).

Many countries dial a trunk ``0`` before a national number at home and drop it after the
country code, so people often write ``+44 (0)20 7946 0958`` or ``+44 020 7946 0958`` for
``+442079460958``. That ``0`` is dropped for the calling codes in ``TRUNK_ZERO``: those whose
national numbering plan (filed with the ITU under ITU-T E.164, and listed as the national
prefix in Google's libphonenumber metadata) uses ``0`` as the trunk prefix, so no national
number there starts with ``0``. Elsewhere the digits are kept as typed: Italy (39), San
Marino (378) and Vatican City (379) keep the leading ``0`` of a fixed-line number in
international form (``+39 06 …``), and Côte d'Ivoire (225) numbers start with ``0`` too.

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
# Calling codes whose numbering plan has the trunk prefix 0 (dropped after the country code).
# Country codes are prefix-free (ITU-T E.164), so the code is the one that starts the digits.
TRUNK_ZERO = frozenset(
    {
        # Europe
        "31", "32", "33", "40", "41", "43", "44", "46", "49",
        "353", "358", "380", "381", "385", "386", "387", "389", "421",
        # Africa
        "20", "27", "212", "213", "233", "234", "254", "255", "256", "260", "263",
        # Americas
        "51", "53", "54", "55", "58",
        # Asia and Oceania
        "60", "61", "62", "63", "64", "66", "81", "82", "84", "86", "90", "91", "92", "93",
        "94", "95", "98", "855", "856", "880", "886", "961", "962", "963", "964", "966",
        "967", "970", "971", "972", "977", "994", "995",
    }
)  # fmt: skip


# Calling codes whose plan gives every number the same length after the code, and how
# the numbers are called in words: "+91 98450" is refused, not kept (w1-6).
NATIONAL_DIGITS: dict[str, tuple[int, str]] = {
    "91": (10, "an Indian number"),
    "1": (10, "a number in the US, Canada and the rest of +1"),
}


# ITU-T E.164 country codes for the countries a business can pick (mirrors the web's
# lib/countries.ts). A country outside the list has no default: its numbers need a code.
CALLING_CODES: dict[str, str] = {
    "AE": "971", "AR": "54", "AT": "43", "AU": "61", "BD": "880", "BE": "32", "BH": "973",
    "BR": "55", "BT": "975", "CA": "1", "CH": "41", "CL": "56", "CN": "86", "CO": "57",
    "CZ": "420", "DE": "49", "DK": "45", "EG": "20", "ES": "34", "FI": "358", "FR": "33",
    "GB": "44", "GR": "30", "HK": "852", "ID": "62", "IE": "353", "IL": "972", "IN": "91",
    "IT": "39", "JP": "81", "KE": "254", "KR": "82", "KW": "965", "LK": "94", "MV": "960",
    "MX": "52", "MY": "60", "NG": "234", "NL": "31", "NO": "47", "NP": "977", "NZ": "64",
    "OM": "968", "PH": "63", "PK": "92", "PL": "48", "PT": "351", "QA": "974", "SA": "966",
    "SE": "46", "SG": "65", "TH": "66", "TR": "90", "US": "1", "VN": "84", "ZA": "27",
}  # fmt: skip
MIN_NATIONAL = 6
MAX_NATIONAL = 13


def calling_code(country: str | None) -> str | None:
    """``"971"`` for ``AE``: the code a number written without one is given; None when the
    country is not known."""
    return CALLING_CODES.get((country or "").upper())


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


def phone(value: str, default_calling_code: str | None = "91") -> str:
    """A phone number in E.164. ``default_calling_code`` is for a number written without
    its country code; None when the business's country is not known."""
    if default_calling_code is not None and not CALLING_CODE.fullmatch(default_calling_code):
        raise AddressError("a calling code has 1 to 3 digits and does not start with 0")
    text = _PHONE_SEPARATORS.sub("", value.strip())
    if text.startswith("00"):
        text = "+" + text[2:]
    if text.startswith("+"):
        digits = _without_trunk_zero(text[1:])
    elif not text.isdigit():
        raise AddressError("a phone number has only digits, spaces, dashes and brackets")
    elif default_calling_code is None:
        raise AddressError(
            "write the number with its country code, like +44 20 7946 0958: the business's "
            "country has no code to add for you"
        )
    elif default_calling_code in NATIONAL_DIGITS:
        digits = _ten_digit_national(text, default_calling_code)
    else:
        digits = _national(text, default_calling_code)
    if not digits.isdigit():
        raise AddressError("a phone number has only digits, spaces, dashes and brackets")
    if digits.startswith("0"):
        raise AddressError("a country code does not start with 0, like +91 or +44")
    if not 7 <= len(digits) <= 15:
        raise AddressError(
            f"that number has {len(digits)} digits with its country code: a phone number "
            "has 7 to 15"
        )
    for code, (size, called) in NATIONAL_DIGITS.items():
        national = digits[len(code) :]
        if digits.startswith(code) and len(national) != size:
            short = "too short" if len(national) < size else "too long"
            raise AddressError(
                f"that number is {short}: it has {len(national)} digits after +{code}, "
                f"and {called} has {size}"
            )
    return f"+{digits}"


def _ten_digit_national(text: str, code: str) -> str:
    """India and the +1 countries: 10 national digits, after any trunk 0 (or the code)."""
    national = text.lstrip("0")
    if len(national) == 10:
        return code + national
    if national.startswith(code) and len(national) == len(code) + 10:
        return national
    if len(national) < 10:
        raise AddressError(
            f"that number is too short: it has {len(national)} digits, and a number "
            "without a country code has 10"
        )
    raise AddressError(
        f"that number has {len(national)} digits: a number without a country code "
        "has 10, so check it, or write it with its country code, like +44 20 7946 0958"
    )


def _national(text: str, code: str) -> str:
    """Another country's national number, given the country's code.

    Where the country dials a trunk ``0`` at home, a number written with it is national
    (``050 123 4567`` → ``+971501234567``), and one written without it that starts with the
    code is read as having the code already (``971501234567``). Elsewhere a number keeps
    its digits as typed (Italy's ``06 …``); it is read as having the code only when the
    code has three digits and seven or more follow (``96598765432`` in Kuwait)."""
    if code in TRUNK_ZERO and text.startswith("0"):
        national = text[1:]
        if national.startswith("0"):
            raise AddressError(
                "a number here starts with one 0 at most; for another country write + and "
                "its country code, like +44 20 7946 0958"
            )
    else:
        rest = len(text) - len(code)
        with_code = (
            MIN_NATIONAL <= rest <= MAX_NATIONAL
            if code in TRUNK_ZERO
            else len(code) == 3 and 7 <= rest <= MAX_NATIONAL
        )
        if text.startswith(code) and with_code:
            return text
        national = text
    if len(national) < MIN_NATIONAL:
        raise AddressError(
            f"that number is too short: it has {len(national)} digits, and a number "
            f"without a country code has at least {MIN_NATIONAL}"
        )
    if len(national) > MAX_NATIONAL or len(code + national) > 15:
        raise AddressError(
            f"that number has {len(national)} digits, which is too many: check it, or "
            "write it with its country code, like +44 20 7946 0958"
        )
    return code + national


def _without_trunk_zero(digits: str) -> str:
    """International digits with a trunk ``0`` after the country code dropped, where the
    country's plan uses one (``440207946…`` → ``44207946…``); others as they are."""
    for size in (1, 2, 3):
        code = digits[:size]
        if code in TRUNK_ZERO and digits[size : size + 1] == "0":
            return code + digits[size + 1 :]
    return digits


def address_hash(organization_id: UUID, kind: Kind, address: str) -> str:
    """The keyed hash of an address already in its one form (``email`` or ``phone``)."""
    key = get_settings().contact_hash_secret
    message = f"{organization_id}\n{kind}\n{address}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def parse(kind: Kind, value: str, default_calling_code: str | None = "91") -> str:
    """``email`` or ``phone`` for a request: a refused address is a 422 naming the field."""
    try:
        return email(value) if kind == "email" else phone(value, default_calling_code)
    except AddressError as exc:
        raise ProblemError(422, f"invalid_{kind}", str(exc)) from None
