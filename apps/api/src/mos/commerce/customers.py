"""Customer references: a keyed hash, never the address itself (backlog 7.6.1).

An order or conversion names its customer by the brand's own customer id, an email address
or a phone number; the first of these given, in that order, becomes the reference. Email
addresses and phone numbers are put in one form first (``mos.contacts.addresses``), so
``Asha@Example.com`` and ``asha@example.com`` are the same customer. The reference is
HMAC-SHA256 under the organization's customer reference key, kept sealed in the vault
(``vault_secret`` purpose ``customer_ref_key``), so the same person has the same reference
in every brand of the organization and an unrelated one in any other organization. The
key is never rotated: a new key would make every earlier reference unmatchable.
"""

import hashlib
import hmac
from dataclasses import dataclass

from mos.contacts import addresses

MAX_CUSTOMER_ID = 200


@dataclass(frozen=True)
class CustomerIn:
    id: str | None = None
    email: str | None = None
    phone: str | None = None
    default_calling_code: str = "91"

    def given(self) -> bool:
        return bool(
            (self.id or "").strip() or (self.email or "").strip() or (self.phone or "").strip()
        )


class CustomerError(ValueError):
    """Why a customer could not be read, in words a person can act on."""


def identity(customer: CustomerIn) -> tuple[str, str] | None:
    """The kind and the normalized value the reference is made of; None when none is given."""
    if customer.id and customer.id.strip():
        value = customer.id.strip()
        if len(value) > MAX_CUSTOMER_ID:
            raise CustomerError(f"a customer id has at most {MAX_CUSTOMER_ID} characters")
        return "id", value
    try:
        if customer.email and customer.email.strip():
            return "email", addresses.email(customer.email)
        if customer.phone and customer.phone.strip():
            return "phone", addresses.phone(customer.phone, customer.default_calling_code)
    except addresses.AddressError as exc:
        raise CustomerError(str(exc)) from None
    return None


def reference(key: bytes, kind: str, value: str) -> str:
    return hmac.new(key, f"mos.customer.v1\n{kind}\n{value}".encode(), hashlib.sha256).hexdigest()


def contact_references(key: bytes, email: str | None, phone: str | None) -> list[str]:
    """The references an order naming this contact carries: one for the email address and
    one for the phone number, as kept on the contact (already in one form). An order named
    by the brand's own customer id cannot be matched to a contact."""
    refs: list[str] = []
    if email:
        refs.append(reference(key, "email", email))
    if phone:
        refs.append(reference(key, "phone", phone))
    return refs
