"""Customer references: a keyed hash, never the address itself (backlog 7.6.1).

An order or conversion names its customer by the brand's own customer id, an email address
or a phone number, or several of them. One reference is stored per order (``identities``
lists every one given; ``mos.commerce.ingest`` picks the one this customer already has, so
an order naming her by email and another by phone, or by her id and email, count as one
customer and reach her contact). With nothing earlier to match, the first given, in that
order, becomes the reference, as it always has, so earlier references never change. Email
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
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.contacts import addresses
from mos.tenancy.models import Organization

MAX_CUSTOMER_ID = 200


@dataclass(frozen=True)
class CustomerIn:
    id: str | None = None
    email: str | None = None
    phone: str | None = None
    # For a phone number written without its country code: the organization's country's
    # (``org_calling_code``); None when that country has no known code.
    default_calling_code: str | None = "91"

    def given(self) -> bool:
        return bool(
            (self.id or "").strip() or (self.email or "").strip() or (self.phone or "").strip()
        )


async def org_calling_code(session: AsyncSession, org_id: UUID) -> str | None:
    """The calling code of the organization's country, for numbers written without one."""
    country = await session.scalar(select(Organization.country).where(Organization.id == org_id))
    return addresses.calling_code(country)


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


def identities(customer: CustomerIn) -> list[tuple[str, str]]:
    """Every identifier given, in the order id, email, phone; the first is ``identity``.
    Only the first must be readable: a later one that cannot be read is left out, as it
    was never used before either."""
    first = identity(customer)
    if first is None:
        return []
    out = [first]
    for kind, raw in (("email", customer.email), ("phone", customer.phone)):
        if kind == first[0] or not (raw and raw.strip()):
            continue
        try:
            value = (
                addresses.email(raw)
                if kind == "email"
                else addresses.phone(raw, customer.default_calling_code)
            )
        except addresses.AddressError:
            continue
        if (kind, value) not in out:
            out.append((kind, value))
    return out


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
