"""Read a brand's contacts' activity and score it (``lead-score@3``). Computed on read:
nothing is stored, so a score always reflects the facts as they are now.

Orders count through the organization's customer reference key (``order_key``): without it
(no order ever named a customer) no order can match a contact."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import case, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce.customers import contact_references
from mos.commerce.models import CustomerOrder, counted
from mos.community.models import CommunityComment
from mos.community.whatsapp import CHANNEL, CONTACT, STOPPED, STOPPED_NO_NUMBER
from mos.contacts import service as contacts
from mos.contacts.models import ConsentEvent, Contact, Suppression
from mos.leads.scoring import (
    HALF_LIFE_DAYS,
    MAX_SCORE,
    POINTS,
    WINDOW,
    Fact,
    FactKind,
    Score,
    score,
)
from mos.whatsapp.models import BroadcastMessage

MAX_LISTED = 200


@dataclass(frozen=True)
class Lead:
    contact: Contact
    score: Score
    # Whether each channel can reach them now, and if not why (``contacts.states``).
    channels: dict[str, contacts.ChannelState] | None = None


async def contact_orders(
    session: AsyncSession,
    brand_id: UUID,
    order_key: bytes | None,
    contacts: Sequence[Contact],
    *,
    since: datetime | None = None,
) -> dict[UUID, list[CustomerOrder]]:
    """Each contact's orders, newest first: the brand's orders whose customer reference is
    that of the contact's email address or phone number, of the contact's own data realm
    (demo orders never reach a live contact)."""
    out: dict[UUID, list[CustomerOrder]] = {c.id: [] for c in contacts}
    if order_key is None or not contacts:
        return out
    owner: dict[tuple[str, str], UUID] = {}
    for contact in contacts:
        for ref in contact_references(order_key, contact.email, contact.phone):
            owner[(ref, contact.data_realm)] = contact.id
    refs = sorted({ref for ref, _ in owner})
    for start in range(0, len(refs), 1_000):
        stmt = select(CustomerOrder).where(
            CustomerOrder.brand_id == brand_id,
            CustomerOrder.customer_ref.in_(refs[start : start + 1_000]),
            counted(),
        )
        if since is not None:
            stmt = stmt.where(CustomerOrder.ordered_at >= since)
        for order in await session.scalars(stmt):
            found = owner.get((order.customer_ref or "", order.data_realm))
            if found is not None:
                out[found].append(order)
    for orders in out.values():
        orders.sort(key=lambda o: (o.ordered_at, o.id), reverse=True)
    return out


async def _facts(
    session: AsyncSession,
    brand_id: UUID,
    since: datetime,
    ids: Sequence[UUID] | None,
    order_key: bytes | None = None,
) -> dict[UUID, list[Fact]]:
    out: dict[UUID, list[Fact]] = {}

    def add(contact_id: UUID, kind: FactKind, at: datetime) -> None:
        out.setdefault(contact_id, []).append(Fact(kind, at))

    # A sign-up recorded while the address was on the do-not-contact list changes nothing
    # (a stop stays until it is lifted), so it is not interest either (lead-score@3).
    blocked = exists().where(
        Suppression.organization_id == Contact.organization_id,
        Suppression.channel == ConsentEvent.channel,
        Suppression.address_hash
        == case((ConsentEvent.channel == "email", Contact.email_hash), else_=Contact.phone_hash),
        Suppression.created_at <= ConsentEvent.recorded_at,
        # Taken off the list later (a STOP sent by mistake): not blocked from then on.
        or_(Suppression.lifted_at.is_(None), Suppression.lifted_at > ConsentEvent.recorded_at),
    )
    consent = (
        select(ConsentEvent.contact_id, ConsentEvent.method, ConsentEvent.occurred_at)
        .join(Contact, Contact.id == ConsentEvent.contact_id)
        .where(
            ConsentEvent.brand_id == brand_id,
            ConsentEvent.status == "opted_in",
            ConsentEvent.method.in_(("form", "double_opt_in")),
            ConsentEvent.occurred_at >= since,
            ~blocked,
        )
    )
    if ids is not None:
        consent = consent.where(ConsentEvent.contact_id.in_(ids))
    for contact_id, method, at in await session.execute(consent):
        add(contact_id, "form_signup" if method == "form" else "double_opt_in", at)

    messages = select(CommunityComment.author_ref, CommunityComment.commented_at).where(
        CommunityComment.brand_id == brand_id,
        CommunityComment.channel == CHANNEL,
        CommunityComment.author_ref.startswith(CONTACT),
        # Spam and a "stop" are not interest.
        CommunityComment.category.is_distinct_from("spam"),
        CommunityComment.note.is_distinct_from(STOPPED),
        CommunityComment.note.is_distinct_from(STOPPED_NO_NUMBER),
        CommunityComment.commented_at >= since,
    )
    if ids is not None:
        messages = messages.where(CommunityComment.author_ref.in_([f"{CONTACT}{i}" for i in ids]))
    for author_ref, at in await session.execute(messages):
        try:
            add(UUID(author_ref.removeprefix(CONTACT)), "whatsapp_message", at)
        except ValueError:
            continue

    reads = select(BroadcastMessage.contact_id, BroadcastMessage.read_at).where(
        BroadcastMessage.brand_id == brand_id,
        BroadcastMessage.read_at.is_not(None),
        BroadcastMessage.read_at >= since,
    )
    if ids is not None:
        reads = reads.where(BroadcastMessage.contact_id.in_(ids))
    for contact_id, read_at in await session.execute(reads):
        if read_at is not None:
            add(contact_id, "broadcast_read", read_at)

    if order_key is not None and ids is not None:
        people_rows = list(
            await session.scalars(
                select(Contact)
                .where(Contact.brand_id == brand_id, Contact.id.in_(ids))
                .order_by(Contact.id)
            )
        )
        orders = await contact_orders(session, brand_id, order_key, people_rows, since=since)
        for contact_id, rows in orders.items():
            for order in rows:
                # An order refunded in full is not a purchase.
                if order.refunded_minor < order.value_minor:
                    add(contact_id, "purchase", order.ordered_at)
    elif order_key is not None:
        for contact_id, at in await _window_purchases(session, brand_id, order_key, since):
            add(contact_id, "purchase", at)
    return out


async def _window_purchases(
    session: AsyncSession, brand_id: UUID, order_key: bytes, since: datetime
) -> list[tuple[UUID, datetime]]:
    """Every contact's purchases since ``since``, for the whole brand: the same match as
    ``contact_orders`` (customer reference and data realm; when two contacts share an
    address the one with the greater id owns it), but one query over the window's orders
    and only the columns needed, not one ``IN`` list per thousand references."""
    owner: dict[tuple[str, str], UUID] = {}
    people = (
        select(Contact.id, Contact.email, Contact.phone, Contact.data_realm)
        .where(Contact.brand_id == brand_id)
        .order_by(Contact.id)
    )
    for contact_id, email, phone, realm in await session.execute(people):
        for ref in contact_references(order_key, email, phone):
            owner[(ref, realm)] = contact_id
    if not owner:
        return []
    orders = select(
        CustomerOrder.customer_ref, CustomerOrder.data_realm, CustomerOrder.ordered_at
    ).where(
        CustomerOrder.brand_id == brand_id,
        CustomerOrder.customer_ref.is_not(None),
        CustomerOrder.ordered_at >= since,
        # An order refunded in full is not a purchase.
        CustomerOrder.refunded_minor < CustomerOrder.value_minor,
        counted(),
    )
    out: list[tuple[UUID, datetime]] = []
    for order_ref, order_realm, at in await session.execute(orders):
        found = owner.get((order_ref or "", order_realm))
        if found is not None:
            out.append((found, at))
    return out


def _rough(facts: Sequence[Fact], now: datetime) -> float | None:
    """``score`` in floats and without rounding each fact's points, to pre-rank cheaply.
    None when ``score`` counts nothing. Within ``_ROUGH_ERROR`` of the exact sum."""
    by_kind: dict[FactKind, list[datetime]] = {}
    for fact in facts:
        if now - WINDOW <= fact.at <= now + timedelta(minutes=5):
            by_kind.setdefault(fact.kind, []).append(fact.at)
    if not by_kind:
        return None
    half_life = float(HALF_LIFE_DAYS)
    total = 0.0
    for kind, (points, limit) in POINTS.items():
        for at in sorted(by_kind.get(kind, []), reverse=True)[:limit]:
            age_days = max((now - at).total_seconds(), 0) / 86_400
            total += points * 2 ** (-(age_days / half_life))
    return min(total, float(MAX_SCORE))


# Each counted fact's points are rounded to 0.01 (at most 0.005 off), and at most this many
# facts count, so the rough sum is within this of the exact one (plus float noise).
_ROUGH_ERROR = 0.005 * sum(limit for _, limit in POINTS.values()) + 1e-6
# A contact whose rough score is this far below the n-th one rounds to a lower whole score
# than every contact at or above the n-th (2 x the error, plus 1 for the rounding to whole).
_ROUGH_MARGIN = 2 * _ROUGH_ERROR + 1


def _shortlist(rough: dict[UUID, float], n: int) -> list[UUID]:
    """The contacts that can be in the top ``n`` by exact score: all whose rough score is
    within ``_ROUGH_MARGIN`` of the n-th highest."""
    if len(rough) <= n:
        return list(rough)
    cut = sorted(rough.values(), reverse=True)[n - 1] - _ROUGH_MARGIN
    return [contact_id for contact_id, value in rough.items() if value >= cut]


async def ranked(
    session: AsyncSession,
    brand_id: UUID,
    now: datetime,
    limit: int = 50,
    *,
    order_key: bytes | None = None,
) -> list[Lead]:
    """The brand's scored contacts, highest first; contacts with no score are left out."""
    facts = await _facts(session, brand_id, now - WINDOW, None, order_key)
    shown = min(limit, MAX_LISTED)
    # Score cheaply first, then exactly only the contacts that can be shown, and load only
    # those (the result is the same as scoring and loading every contact).
    rough = {
        contact_id: value
        for contact_id, fs in facts.items()
        if (value := _rough(fs, now)) is not None
    }
    leads: list[Lead] = []
    while rough and shown > 0:
        candidates = _shortlist(rough, shown)
        rows = {
            c.id: c
            for c in await session.scalars(
                select(Contact).where(Contact.brand_id == brand_id, Contact.id.in_(candidates))
            )
        }
        missing = [contact_id for contact_id in candidates if contact_id not in rows]
        if missing:
            # A fact naming a contact that is not (or no longer) the brand's: it is not listed.
            for contact_id in missing:
                del rough[contact_id]
            continue
        leads = [Lead(rows[c], score(facts[c], now)) for c in candidates]
        break
    leads = [lead for lead in leads if lead.score.value is not None]
    leads.sort(key=lambda lead: (-(lead.score.value or 0), str(lead.contact.id)))
    leads = leads[:shown]
    reach = await contacts.states(session, [lead.contact for lead in leads])
    return [Lead(lead.contact, lead.score, reach[lead.contact.id]) for lead in leads]


async def one(
    session: AsyncSession,
    brand_id: UUID,
    contact_id: UUID,
    now: datetime,
    *,
    order_key: bytes | None = None,
) -> Lead:
    """One contact's score, or why there is none (404 for another brand's contact)."""
    contact = await contacts.get(session, brand_id, contact_id)
    facts = await _facts(session, brand_id, now - WINDOW, [contact.id], order_key)
    reach = await contacts.states(session, [contact])
    return Lead(contact, score(facts.get(contact.id, []), now), reach[contact.id])
