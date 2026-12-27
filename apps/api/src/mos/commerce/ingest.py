"""Receiving orders and conversions, once each (backlog 7.6.1).

Both the signed API and file imports come here. Each item is keyed by the brand and its
external id (``dedup_key``):

- new: stored (``created``);
- the same again: nothing changes (``duplicate``), however often it is sent;
- an order sent again with refunds we did not have: the refunds are added and the order's
  refunded total goes up (``updated``); a refund id we have is never counted twice;
- the same id with a different time, currency, value, margin or customer: refused
  (``external_id_conflict``), since counting it would double it and replacing it would
  rewrite what was reported;
- refunds past the order's value: refused (``refund_exceeds_value``).

One item's refusal never affects another's. Inbound data, not a side effect: no Action
Gateway; the caller audits each batch.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import attribution, customers, utm
from mos.commerce.models import (
    MAX_MINOR,
    MAX_REFERRAL_CODE,
    MAX_TOUCHPOINTS,
    REFERRAL_CODE,
    AttributionRecord,
    Checkout,
    Conversion,
    CustomerOrder,
    OrderRefund,
    OrderTouchpoint,
)
from mos.contacts import addresses
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.core.money import KNOWN_CURRENCIES, exponent
from mos.vault import secrets

Outcome = Literal["created", "duplicate", "updated", "rejected"]
FUTURE_SLACK = timedelta(minutes=5)
MAX_REFUNDS = 50


@dataclass(frozen=True)
class RefundIn:
    external_id: str
    amount_minor: int
    refunded_at: datetime


@dataclass(frozen=True)
class TouchpointRaw:
    """A touchpoint as sent: when, and its UTM values and click ids, given one by one or in
    the landing page's address (``url``); values given one by one win."""

    occurred_at: datetime
    params: dict[str, str | None] = field(default_factory=dict)
    url: str | None = None


@dataclass(frozen=True)
class OrderIn:
    external_id: str
    ordered_at: datetime
    currency: str
    value_minor: int
    margin_minor: int | None = None
    customer: customers.CustomerIn | None = None
    refunds: Sequence[RefundIn] = ()
    # Kept with a new order only; an order sent again keeps the touchpoints it came with.
    touchpoints: Sequence[TouchpointRaw] = ()
    # Kept with a new order only, like touchpoints (backlog H.2.2).
    referral_code: str | None = None
    # In-process callers adding a refund to an order they made (an undone payment-link
    # payment): the customer is the order's own, as first received. Never set from the API.
    same_customer: bool = False


@dataclass(frozen=True)
class ConversionIn:
    external_id: str
    name: str
    occurred_at: datetime
    value_minor: int | None = None
    currency: str | None = None
    customer: customers.CustomerIn | None = None


@dataclass(frozen=True)
class CheckoutIn:
    external_id: str
    started_at: datetime
    currency: str
    value_minor: int
    customer: customers.CustomerIn | None = None
    summary: str | None = None
    resume_url: str | None = None


@dataclass(frozen=True)
class ItemResult:
    external_id: str
    outcome: Outcome
    id: UUID | None = None
    code: str | None = None
    detail: str | None = None
    refunds_added: int = 0


@dataclass
class Received:
    """Where the items came from: the signed API (with the key), a file (by a person) or a
    payment recorded against a payment link (``paylink``, orders only)."""

    source: Literal["api", "csv", "demo", "paylink"]
    realm: Literal["live", "demo", "test"]
    received_with: UUID | None = None
    imported_by: UUID | None = None
    results: list[ItemResult] = field(default_factory=list)

    def count(self, outcome: Outcome) -> int:
        return sum(1 for r in self.results if r.outcome == outcome)

    def summary(self) -> dict[str, int]:
        return {
            "created": self.count("created"),
            "duplicate": self.count("duplicate"),
            "updated": self.count("updated"),
            "rejected": self.count("rejected"),
            "refunds_added": sum(r.refunds_added for r in self.results),
        }


class ItemError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def dedup_key(
    kind: Literal["order", "conversion", "checkout"], brand_id: UUID, external_id: str
) -> str:
    return hashlib.sha256(f"{kind}\n{brand_id}\n{external_id}".encode()).hexdigest()


def _hash(parts: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _currency(value: str) -> str:
    code = value.strip().upper()
    if code not in KNOWN_CURRENCIES:
        # Three letters are not enough: "XXX" or a typo would split every ratio by currency.
        raise ItemError(
            "invalid_currency",
            f"{value.strip()[:10]!r} is not a currency code (ISO 4217), for example INR or USD",
        )
    exponent(code)
    return code


def _external_id(value: str) -> str:
    text = value.strip()
    if not text or len(text) > 200 or not text.isprintable():
        raise ItemError("invalid_external_id", "an external id has 1 to 200 printable characters")
    return text


def _referral_code(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    code = value.strip().upper()
    if len(code) > MAX_REFERRAL_CODE or not re.fullmatch(REFERRAL_CODE, code):
        raise ItemError(
            "invalid_referral_code",
            f"a referral code has 1 to {MAX_REFERRAL_CODE} letters, digits and hyphens",
        )
    return code


def _when(value: datetime, now: datetime, what: str) -> datetime:
    if value.tzinfo is None:
        raise ItemError(
            "invalid_time", f"{what} needs a time zone (for example 2026-03-01T10:00:00Z)"
        )
    if value > now + FUTURE_SLACK:
        raise ItemError("invalid_time", f"{what} is in the future")
    return value


def _amount(value: int, what: str, *, allow_negative: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ItemError("invalid_amount", f"{what} is a whole number of minor units")
    if value < 0 and not allow_negative:
        raise ItemError("invalid_amount", f"{what} cannot be negative")
    if not -MAX_MINOR <= value <= MAX_MINOR:
        raise ItemError("invalid_amount", f"{what} is too large")
    return value


class _RefKey:
    """The organization's customer reference key, opened once per batch when an item names a
    customer. Made (the first time) before any item's savepoint, so an item refused later
    cannot roll the key back while other items already used it."""

    def __init__(self, session: AsyncSession, ctx: OrgContext, keyring: secrets.Keyring) -> None:
        self._session, self._ctx, self._keyring = session, ctx, keyring
        self._key: bytes | None = None

    @property
    def key(self) -> bytes | None:
        return self._key

    async def prepare(self, wanted: bool) -> None:
        if wanted and self._key is None:
            _, self._key = await secrets.ensure(
                self._session, self._ctx, self._keyring, "customer_ref_key"
            )

    async def ref(
        self,
        customer: customers.CustomerIn | None,
        brand_id: UUID,
        *,
        kept: str | None = None,
    ) -> str | None:
        """The reference to store: see ``resolve``. ``kept``: the reference of the item as
        first received, used again when it is one of this customer's, so sending an item
        again never reads as a change of customer."""
        if customer is None or not customer.given():
            return None
        if self._key is None:
            # prepare() runs first; identities() still raises for an unreadable address.
            try:
                customers.identities(customer)
            except customers.CustomerError as exc:
                raise ItemError("invalid_customer", str(exc)) from None
            raise ItemError("invalid_customer", "the customer reference key is not open")
        try:
            return await resolve(self._session, self._ctx, self._key, brand_id, customer, kept)
        except customers.CustomerError as exc:
            raise ItemError("invalid_customer", str(exc)) from None


async def _contact_refs(
    session: AsyncSession,
    ctx: OrgContext,
    key: bytes,
    brand_id: UUID,
    found: Sequence[tuple[str, str]],
) -> list[str]:
    """The references of the brand's contacts with any of these email addresses or phone
    numbers (each contact's email first, then phone)."""
    hashes = [
        addresses.address_hash(ctx.org_id, "email" if kind == "email" else "phone", value)
        for kind, value in found
        if kind in ("email", "phone")
    ]
    if not hashes:
        return []
    rows = await session.execute(
        select(Contact.email, Contact.phone)
        .where(
            Contact.brand_id == brand_id,
            or_(Contact.email_hash.in_(hashes), Contact.phone_hash.in_(hashes)),
        )
        .order_by(Contact.created_at, Contact.id)
    )
    out: list[str] = []
    for email, phone in rows:
        out.extend(customers.contact_references(key, email, phone))
    return out


async def resolve(
    session: AsyncSession,
    ctx: OrgContext,
    key: bytes,
    brand_id: UUID,
    customer: customers.CustomerIn,
    kept: str | None = None,
) -> str | None:
    """The one reference an item naming this customer stores, so one person is one
    customer however each order names her (t5-1, t2-1):

    1. every reference she can have: one per identifier given (id, email, phone) and those
       of the brand's contact with that email address or phone number (so an order by
       email and one by phone meet through her contact);
    2. ``kept`` when it is one of them (the item sent again);
    3. else one the brand's orders or checkouts already use, a contact's first (so the
       order reaches her contact page), so earlier references stay as they are;
    4. else a contact's reference, else the first identifier given (the rule before).
    """
    found = customers.identities(customer)
    if not found:
        return None
    given = [customers.reference(key, kind, value) for kind, value in found]
    of_contact = await _contact_refs(session, ctx, key, brand_id, found)
    every = list(dict.fromkeys([*given, *of_contact]))
    if kept is not None and kept in every:
        return kept
    return _pick(given, of_contact, await _used(session, brand_id, every))


async def _used(session: AsyncSession, brand_id: UUID, refs: Sequence[str]) -> set[str]:
    """Which of these references the brand's orders or checkouts already use."""
    used: set[str] = set()
    for start in range(0, len(refs), _IN_LIST):
        part = refs[start : start + _IN_LIST]
        for model in (CustomerOrder, Checkout):
            used.update(
                await session.scalars(
                    select(model.customer_ref)
                    .where(model.brand_id == brand_id, model.customer_ref.in_(part))
                    .distinct()
                )
            )
    return used


def _pick(given: Sequence[str], of_contact: Sequence[str], used: set[str]) -> str:
    """Rules 3 and 4 of ``resolve`` (``kept`` did not match)."""
    every = list(dict.fromkeys([*given, *of_contact]))
    for pick in (
        [r for r in every if r in used and r in of_contact],
        [r for r in every if r in used],
        [r for r in given if r in of_contact],
        of_contact,
    ):
        if pick:
            return pick[0]
    return given[0]


async def customer_reference(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    customer: customers.CustomerIn,
    brand_id: UUID | None = None,
) -> str | None:
    """The customer's reference, as an order naming them would get (for referral codes and
    loyalty). Raises ``customers.CustomerError`` for an address that cannot be read."""
    found = customers.identity(customer)
    if found is None:
        return None
    _, key = await secrets.ensure(session, ctx, keyring, "customer_ref_key")
    if brand_id is None:
        return customers.reference(key, *found)
    return await resolve(session, ctx, key, brand_id, customer)


@dataclass(frozen=True)
class _Checked:
    """An order item as read, before anything is looked up."""

    external_id: str
    key: str
    currency: str
    ordered_at: datetime
    value: int
    margin: int | None
    refunds: dict[str, RefundIn]
    touchpoints: list[attribution.TouchpointIn]
    referral_code: str | None

    def content(self, customer_ref: str | None) -> str:
        return _hash(
            {
                "ordered_at": self.ordered_at.astimezone(UTC).isoformat(),
                "currency": self.currency,
                "value": self.value,
                "margin": self.margin,
                "customer": customer_ref,
            }
        )


def _check(item: OrderIn, brand_id: UUID, now: datetime) -> _Checked:
    external_id = _external_id(item.external_id)
    currency = _currency(item.currency)
    ordered_at = _when(item.ordered_at, now, "ordered_at")
    value = _amount(item.value_minor, "the order's value (value_minor)")
    margin = (
        None
        if item.margin_minor is None
        else _amount(item.margin_minor, "the margin (margin_minor)", allow_negative=True)
    )
    if len(item.refunds) > MAX_REFUNDS:
        raise ItemError("too_many_refunds", f"at most {MAX_REFUNDS} refunds per order")
    refunds: dict[str, RefundIn] = {}
    for refund in item.refunds:
        refund_id = _external_id(refund.external_id)
        if refund_id in refunds:
            raise ItemError("duplicate_refund_id", f"refund {refund_id!r} is given twice")
        refunds[refund_id] = RefundIn(
            refund_id,
            _amount(refund.amount_minor, "a refund's amount (amount_minor)"),
            _when(refund.refunded_at, now, "refunded_at"),
        )
        if refunds[refund_id].amount_minor == 0:
            raise ItemError("invalid_amount", "a refund must be more than zero")
        if refunds[refund_id].refunded_at < ordered_at:
            raise ItemError("invalid_time", "refunded_at is before the order was placed")
    if len(item.touchpoints) > MAX_TOUCHPOINTS:
        raise ItemError("too_many_touchpoints", f"at most {MAX_TOUCHPOINTS} touchpoints per order")
    touchpoints = []
    for t in item.touchpoints:
        if t.url is not None and len(t.url) > 2000:
            raise ItemError("invalid_touchpoint", "a touchpoint's url has at most 2,000 characters")
        touchpoints.append(
            attribution.TouchpointIn(
                _when(t.occurred_at, now, "a touchpoint's occurred_at"), utm.read(t.params, t.url)
            )
        )
    referral_code = _referral_code(item.referral_code)
    return _Checked(
        external_id,
        dedup_key("order", brand_id, external_id),
        currency,
        ordered_at,
        value,
        margin,
        refunds,
        touchpoints,
        referral_code,
    )


async def _order(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    item: OrderIn,
    received: Received,
    refs: _RefKey,
    now: datetime,
) -> ItemResult:
    c = _check(item, brand_id, now)
    external_id, currency, ordered_at, value, margin = (
        c.external_id,
        c.currency,
        c.ordered_at,
        c.value,
        c.margin,
    )
    refunds, touchpoints, referral_code, key = c.refunds, c.touchpoints, c.referral_code, c.key
    kept = await session.scalar(
        select(CustomerOrder.customer_ref).where(
            CustomerOrder.organization_id == ctx.org_id, CustomerOrder.dedup_key == key
        )
    )
    customer_ref = (
        kept if item.same_customer else await refs.ref(item.customer, brand_id, kept=kept)
    )
    content = c.content(customer_ref)
    order_id = await session.scalar(
        insert(CustomerOrder)
        .values(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            source=received.source,
            external_id=external_id,
            dedup_key=key,
            content_hash=content,
            ordered_at=ordered_at,
            currency=currency,
            value_minor=value,
            refunded_minor=0,
            margin_minor=margin,
            customer_ref=customer_ref,
            referral_code=referral_code,
            data_realm=received.realm,
            received_with=received.received_with,
            imported_by=received.imported_by,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "dedup_key"])
        .returning(CustomerOrder.id)
    )
    created = order_id is not None
    row: CustomerOrder | None = await session.scalar(
        select(CustomerOrder)
        .where(CustomerOrder.organization_id == ctx.org_id, CustomerOrder.dedup_key == key)
        .with_for_update()
    )
    assert row is not None  # noqa: S101 - just inserted or found by the unique key
    if created and touchpoints:
        await attribution.record(session, ctx, row, touchpoints)
    if not created and row.content_hash != content:
        raise ItemError(
            "external_id_conflict",
            "an order with this id was received with another time, currency, value, margin "
            "or customer; it is kept as first received",
        )
    if not created and row.data_realm != received.realm:
        raise ItemError("external_id_conflict", "an order with this id is in another realm")
    if not created and (row.source == "paylink") != (received.source == "paylink"):
        # A payment-link order is refunded only when its payment is undone (models.counted),
        # so no shop file or API call may refund it, nor a payment take over a shop order.
        raise ItemError(
            "external_id_conflict",
            "an order with this id is a payment recorded against a payment link; "
            "undo the payment on its link instead",
        )
    known = {
        r.external_id: r
        for r in await session.scalars(select(OrderRefund).where(OrderRefund.order_id == row.id))
    }
    added = []
    for refund_id, refund in refunds.items():
        had = known.get(refund_id)
        if had is not None:
            if had.amount_minor != refund.amount_minor:
                raise ItemError(
                    "refund_conflict",
                    f"refund {refund_id!r} was received with another amount; "
                    "it is kept as first received",
                )
            continue
        added.append(refund)
    total = row.refunded_minor + sum(r.amount_minor for r in added)
    if total > row.value_minor:
        raise ItemError("refund_exceeds_value", "the refunds would be more than the order's value")
    for refund in added:
        session.add(
            OrderRefund(
                organization_id=ctx.org_id,
                order_id=row.id,
                external_id=refund.external_id,
                amount_minor=refund.amount_minor,
                refunded_at=refund.refunded_at,
            )
        )
    if added:
        row.refunded_minor = total
        row.updated_at = func.now()
    await session.flush()
    outcome: Outcome = "created" if created else ("updated" if added else "duplicate")
    return ItemResult(external_id, outcome, row.id, refunds_added=len(added))


async def _conversion(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    item: ConversionIn,
    received: Received,
    refs: _RefKey,
    now: datetime,
) -> ItemResult:
    external_id = _external_id(item.external_id)
    name = item.name.strip().lower()
    if (
        not name
        or len(name) > 60
        or not name[0].isalpha()
        or not all(c.isascii() and (c.isalnum() or c == "_") for c in name)
    ):
        raise ItemError("invalid_name", "a conversion name is a word like lead or signup")
    occurred_at = _when(item.occurred_at, now, "occurred_at")
    if (item.value_minor is None) != (item.currency is None):
        raise ItemError("invalid_amount", "a value needs its currency, and a currency its value")
    value = (
        None if item.value_minor is None else _amount(item.value_minor, "the value (value_minor)")
    )
    currency = None if item.currency is None else _currency(item.currency)
    key = dedup_key("conversion", brand_id, external_id)
    kept = await session.scalar(
        select(Conversion.customer_ref).where(
            Conversion.organization_id == ctx.org_id, Conversion.dedup_key == key
        )
    )
    customer_ref = await refs.ref(item.customer, brand_id, kept=kept)
    content = _hash(
        {
            "name": name,
            "occurred_at": occurred_at.astimezone(UTC).isoformat(),
            "value": value,
            "currency": currency,
            "customer": customer_ref,
        }
    )
    made = await session.scalar(
        insert(Conversion)
        .values(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            source=received.source,
            external_id=external_id,
            dedup_key=key,
            content_hash=content,
            name=name,
            occurred_at=occurred_at,
            value_minor=value,
            currency=currency,
            customer_ref=customer_ref,
            data_realm=received.realm,
            received_with=received.received_with,
            imported_by=received.imported_by,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "dedup_key"])
        .returning(Conversion.id)
    )
    if made is not None:
        return ItemResult(external_id, "created", made)
    row = await session.scalar(
        select(Conversion).where(
            Conversion.organization_id == ctx.org_id, Conversion.dedup_key == key
        )
    )
    assert row is not None  # noqa: S101 - the unique key said it exists
    if row.content_hash != content or row.data_realm != received.realm:
        raise ItemError(
            "external_id_conflict",
            "a conversion with this id was received with other details; "
            "it is kept as first received",
        )
    return ItemResult(external_id, "duplicate", row.id)


async def orders(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    items: Sequence[OrderIn],
    received: Received,
    *,
    now: datetime,
) -> Received:
    """Each item as ``_order`` takes it, one after another, settled up to ``BATCH`` at a
    time (t2-1 round 3: a 5,000-row file took 44 s at 11 statements a row). A batch reads
    its orders already received, their refunds, the contacts of its customers and the
    references in use at once; then stores its new orders, their touchpoints, shares and
    refunds at once, and settles an order already received (a duplicate or a refusal)
    from what it read. Only an order that gains refunds goes through ``_order``, in its
    own savepoint. The results are the same as one by one."""
    refs = _RefKey(session, ctx, keyring)
    await refs.prepare(any(i.customer is not None and i.customer.given() for i in items))
    results: list[ItemResult | None] = [None] * len(items)
    chunk: list[tuple[int, _Checked]] = []
    keys: set[str] = set()
    for index, item in enumerate(items):
        try:
            checked = _check(item, brand_id, now)
        except ItemError as exc:
            results[index] = _refused(item, exc)
            continue
        # An id met again is read after the first is stored, as one by one.
        if len(chunk) >= BATCH or checked.key in keys:
            await _batch(session, ctx, brand_id, items, chunk, received, refs, now, results)
            chunk, keys = [], set()
        chunk.append((index, checked))
        keys.add(checked.key)
    if chunk:
        await _batch(session, ctx, brand_id, items, chunk, received, refs, now, results)
    for result in results:
        assert result is not None  # noqa: S101 - every item is settled above
        received.results.append(result)
    return received


BATCH = 500
# Values in one ``IN (...)`` list, well under the 32,767 bind parameters of a statement.
_IN_LIST = 5_000


def _refused(item: OrderIn, exc: ItemError) -> ItemResult:
    return ItemResult(item.external_id[:200], "rejected", code=exc.code, detail=str(exc))


class _RacedError(Exception):
    """An order of the batch was stored by someone else between the read and the insert."""


@dataclass(frozen=True)
class _Found:
    id: UUID
    customer_ref: str | None
    content_hash: str
    data_realm: str
    source: str
    refunded_minor: int
    value_minor: int


@dataclass
class _Lookups:
    """What a batch reads at once: its orders already received (by dedup key) and their
    refunds (by order, external id to amount); per item, the references of the
    identifiers given, of the brand's contacts with that email address or phone number,
    or why the customer cannot be read."""

    found: dict[str, _Found]
    refunds: dict[UUID, dict[str, int]] = field(default_factory=dict)
    given: dict[int, list[str]] = field(default_factory=dict)
    of_contact: dict[int, list[str]] = field(default_factory=dict)
    errors: dict[int, ItemError] = field(default_factory=dict)


async def _lookups(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    items: Sequence[OrderIn],
    chunk: Sequence[tuple[int, _Checked]],
    refs: _RefKey,
) -> _Lookups:
    rows = await session.execute(
        select(
            CustomerOrder.dedup_key,
            CustomerOrder.id,
            CustomerOrder.customer_ref,
            CustomerOrder.content_hash,
            CustomerOrder.data_realm,
            CustomerOrder.source,
            CustomerOrder.refunded_minor,
            CustomerOrder.value_minor,
        ).where(
            CustomerOrder.organization_id == ctx.org_id,
            CustomerOrder.dedup_key.in_([c.key for _, c in chunk]),
        )
    )
    out = _Lookups(
        {
            dedup: _Found(order_id, ref, content, realm, source, refunded, value)
            for dedup, order_id, ref, content, realm, source, refunded, value in rows
        }
    )
    with_refunds = [out.found[c.key].id for _, c in chunk if c.key in out.found and c.refunds]
    if with_refunds:
        for order_id, external_id, amount in await session.execute(
            select(OrderRefund.order_id, OrderRefund.external_id, OrderRefund.amount_minor).where(
                OrderRefund.organization_id == ctx.org_id, OrderRefund.order_id.in_(with_refunds)
            )
        ):
            out.refunds.setdefault(order_id, {})[external_id] = amount
    key = refs.key
    hashed: dict[int, set[str]] = {}
    for index, _ in chunk:
        customer = items[index].customer
        if items[index].same_customer or customer is None or not customer.given():
            continue
        try:
            found = customers.identities(customer)
        except customers.CustomerError as exc:
            out.errors[index] = ItemError("invalid_customer", str(exc))
            continue
        if key is None:
            out.errors[index] = ItemError(
                "invalid_customer", "the customer reference key is not open"
            )
            continue
        out.given[index] = [customers.reference(key, kind, value) for kind, value in found]
        hashed[index] = {
            addresses.address_hash(ctx.org_id, "email" if kind == "email" else "phone", value)
            for kind, value in found
            if kind in ("email", "phone")
        }
    wanted = sorted({h for hs in hashed.values() for h in hs})
    if key is None or not wanted:
        return out
    # As ``_contact_refs``, for every item at once: each contact's references, oldest first.
    contacts_found = (
        await session.execute(
            select(Contact.email, Contact.phone, Contact.email_hash, Contact.phone_hash)
            .where(
                Contact.brand_id == brand_id,
                or_(Contact.email_hash.in_(wanted), Contact.phone_hash.in_(wanted)),
            )
            .order_by(Contact.created_at, Contact.id)
        )
    ).all()
    by_hash: dict[str, list[int]] = {}
    for position, (_, _, email_hash, phone_hash) in enumerate(contacts_found):
        for h in {email_hash, phone_hash}:
            if h is not None:
                by_hash.setdefault(h, []).append(position)
    for index, hs in hashed.items():
        positions = sorted({p for h in hs for p in by_hash.get(h, ())})
        out.of_contact[index] = [
            ref
            for p in positions
            for ref in customers.contact_references(key, contacts_found[p][0], contacts_found[p][1])
        ]
    return out


async def _batch(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    items: Sequence[OrderIn],
    chunk: Sequence[tuple[int, _Checked]],
    received: Received,
    refs: _RefKey,
    now: datetime,
    results: list[ItemResult | None],
) -> None:
    """Settle one batch of items with distinct dedup keys, as ``_order`` one by one would."""
    seen = await _lookups(session, ctx, brand_id, items, chunk, refs)
    wanted = [
        ref
        for index, c in chunk
        if c.key not in seen.found
        for ref in [*seen.given.get(index, ()), *seen.of_contact.get(index, ())]
    ]
    used = await _used(session, brand_id, list(dict.fromkeys(wanted)))
    fresh: list[tuple[int, _Checked, str | None]] = []
    again: list[int] = []
    for index, c in chunk:
        item = items[index]
        try:
            if index in seen.errors:
                raise seen.errors[index]
            row = seen.found.get(c.key)
            if row is None:
                ref = _new_ref(item, seen, index, used)
                if sum(r.amount_minor for r in c.refunds.values()) > c.value:
                    raise ItemError(
                        "refund_exceeds_value", "the refunds would be more than the order's value"
                    )
                fresh.append((index, c, ref))
                # Later items see this order's reference in use, as one by one.
                if ref is not None:
                    used.add(ref)
            elif _unchanged(item, c, row, seen, index, received):
                results[index] = ItemResult(c.external_id, "duplicate", row.id)
            else:
                again.append(index)
        except ItemError as exc:
            results[index] = _refused(item, exc)
    if fresh:
        try:
            async with session.begin_nested():
                await _store(session, ctx, brand_id, fresh, received, results)
        except _RacedError:
            # Someone stored one of these orders meanwhile: take the batch one by one.
            again = [index for index, _ in chunk]
    for index in again:
        try:
            async with session.begin_nested():
                results[index] = await _order(
                    session, ctx, brand_id, items[index], received, refs, now
                )
        except ItemError as exc:
            results[index] = _refused(items[index], exc)


def _new_ref(item: OrderIn, seen: _Lookups, index: int, used: set[str]) -> str | None:
    """The reference ``resolve`` gives a new order (nothing kept), from what was read."""
    if item.same_customer:
        return None
    given = seen.given.get(index)
    if given is None:
        return None
    return _pick(given, seen.of_contact.get(index, []), used)


def _unchanged(
    item: OrderIn, c: _Checked, row: _Found, seen: _Lookups, index: int, received: Received
) -> bool:
    """For an order already received, as ``_order`` checks it: True when nothing changes
    (a duplicate), False when it gains refunds; raises its refusal."""
    if item.same_customer:
        same = True
        ref = row.customer_ref
    else:
        given = seen.given.get(index)
        if given is None:
            ref = None
            same = True
        else:
            # ``resolve`` keeps the order's reference when it is one of hers, else gives
            # another, whose content hash cannot match.
            every = {*given, *seen.of_contact.get(index, ())}
            ref = row.customer_ref
            same = ref is not None and ref in every
    if not same or row.content_hash != c.content(ref):
        raise ItemError(
            "external_id_conflict",
            "an order with this id was received with another time, currency, value, margin "
            "or customer; it is kept as first received",
        )
    if row.data_realm != received.realm:
        raise ItemError("external_id_conflict", "an order with this id is in another realm")
    if (row.source == "paylink") != (received.source == "paylink"):
        raise ItemError(
            "external_id_conflict",
            "an order with this id is a payment recorded against a payment link; "
            "undo the payment on its link instead",
        )
    known = seen.refunds.get(row.id, {})
    for refund_id, refund in c.refunds.items():
        had = known.get(refund_id)
        if had is not None and had != refund.amount_minor:
            raise ItemError(
                "refund_conflict",
                f"refund {refund_id!r} was received with another amount; "
                "it is kept as first received",
            )
    # Refunds we do not have yet: ``_order`` adds them (or refuses them past the value).
    return all(refund_id in known for refund_id in c.refunds)


async def _store(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fresh: Sequence[tuple[int, _Checked, str | None]],
    received: Received,
    results: list[ItemResult | None],
) -> None:
    """Insert a batch's new orders with their touchpoints, shares and refunds; raises
    ``_RacedError`` (the caller's savepoint undoes it) when one of them already exists."""
    orders: list[dict[str, object]] = []
    points: list[dict[str, object]] = []
    shares: list[dict[str, object]] = []
    refunds: list[dict[str, object]] = []
    for index, c, ref in fresh:
        order_id = uuid7()
        orders.append(
            {
                "id": order_id,
                "organization_id": ctx.org_id,
                "brand_id": brand_id,
                "source": received.source,
                "external_id": c.external_id,
                "dedup_key": c.key,
                "content_hash": c.content(ref),
                "ordered_at": c.ordered_at,
                "currency": c.currency,
                "value_minor": c.value,
                # Its refunds are stored with it (the total is checked above).
                "refunded_minor": sum(r.amount_minor for r in c.refunds.values()),
                "margin_minor": c.margin,
                "customer_ref": ref,
                "referral_code": c.referral_code,
                "data_realm": received.realm,
                "received_with": received.received_with,
                "imported_by": received.imported_by,
            }
        )
        if c.touchpoints:
            p, s = attribution.rows(ctx, brand_id, order_id, c.ordered_at, c.touchpoints)
            points.extend(p)
            shares.extend(s)
        refunds.extend(
            {
                "id": uuid7(),
                "organization_id": ctx.org_id,
                "order_id": order_id,
                "external_id": r.external_id,
                "amount_minor": r.amount_minor,
                "refunded_at": r.refunded_at,
            }
            for r in c.refunds.values()
        )
        results[index] = ItemResult(
            c.external_id, "created", order_id, refunds_added=len(c.refunds)
        )
    stored = set(
        await session.scalars(
            insert(CustomerOrder)
            .on_conflict_do_nothing(index_elements=["organization_id", "dedup_key"])
            .returning(CustomerOrder.dedup_key),
            orders,
        )
    )
    if len(stored) != len(orders):
        raise _RacedError
    # Touchpoints before the shares that name them; each list in one statement or a few.
    for model, values in (
        (OrderTouchpoint, points),
        (AttributionRecord, shares),
        (OrderRefund, refunds),
    ):
        if values:
            await session.execute(insert(model), values)


async def conversions(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    items: Sequence[ConversionIn],
    received: Received,
    *,
    now: datetime,
) -> Received:
    refs = _RefKey(session, ctx, keyring)
    await refs.prepare(any(i.customer is not None and i.customer.given() for i in items))
    for item in items:
        try:
            async with session.begin_nested():
                result = await _conversion(session, ctx, brand_id, item, received, refs, now)
        except ItemError as exc:
            result = ItemResult(item.external_id[:200], "rejected", code=exc.code, detail=str(exc))
        received.results.append(result)
    return received


async def _contact_of(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, customer: customers.CustomerIn | None
) -> UUID | None:
    """The brand's contact with the customer's email address, else phone number."""
    if customer is None:
        return None
    for value in (customer.email, customer.phone):
        if value and value.strip():
            found = await contacts.find(
                session, ctx, brand_id, value, customer.default_calling_code
            )
            if found is not None:
                return found.id
    return None


async def _checkout(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    item: CheckoutIn,
    received: Received,
    refs: _RefKey,
    now: datetime,
) -> ItemResult:
    external_id = _external_id(item.external_id)
    started_at = _when(item.started_at, now, "started_at")
    currency = _currency(item.currency)
    value = _amount(item.value_minor, "the value (value_minor)")
    summary = None if item.summary is None else " ".join(item.summary.split())[:200] or None
    url = item.resume_url
    if url is not None and (not url.startswith("https://") or len(url) > 2000):
        raise ItemError("invalid_resume_url", "a resume link is an https address of 2,000 or less")
    customer_ref = await refs.ref(item.customer, brand_id)
    contact_id = await _contact_of(session, ctx, brand_id, item.customer)
    made = await session.scalar(
        insert(Checkout)
        .values(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            source=received.source,
            external_id=external_id,
            dedup_key=dedup_key("checkout", brand_id, external_id),
            started_at=started_at,
            currency=currency,
            value_minor=value,
            summary=summary,
            resume_url=url,
            customer_ref=customer_ref,
            contact_id=contact_id,
            status="open",
            data_realm=received.realm,
            received_with=received.received_with,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "dedup_key"])
        .returning(Checkout.id)
    )
    if made is not None:
        return ItemResult(external_id, "created", made)
    found = await session.scalar(
        select(Checkout.id).where(
            Checkout.organization_id == ctx.org_id,
            Checkout.dedup_key == dedup_key("checkout", brand_id, external_id),
        )
    )
    return ItemResult(external_id, "duplicate", found)


async def checkouts(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    items: Sequence[CheckoutIn],
    received: Received,
    *,
    now: datetime,
) -> Received:
    """Started checkouts (backlog H.3.1), each once by its external id; kept as first
    received."""
    refs = _RefKey(session, ctx, keyring)
    await refs.prepare(any(i.customer is not None and i.customer.given() for i in items))
    for item in items:
        try:
            async with session.begin_nested():
                result = await _checkout(session, ctx, brand_id, item, received, refs, now)
        except ItemError as exc:
            result = ItemResult(item.external_id[:200], "rejected", code=exc.code, detail=str(exc))
        received.results.append(result)
    return received
