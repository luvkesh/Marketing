"""Contacts, their consent and the suppression list (backlog 6.5.1, 6.5.2).

A contact can be reached on a channel only when all of these hold, checked again by every
send (6.5.3):

- it has an address for the channel (email for email, a phone number for WhatsApp);
- its newest consent event for the channel and purpose ``marketing`` is an opt-in, which
  names the notice the person agreed to and how we know (evidence);
- the address is not on the organization's suppression list for the channel.

Recording an opt-out also suppresses the address for the whole organization, so a later
import or another brand cannot mail it again. Audit events never carry an address.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, literal_column, or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.contacts import addresses
from mos.contacts.models import (
    CHANNELS,
    MAX_TAG,
    MAX_TAGS,
    ConsentEvent,
    Contact,
    Suppression,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7

Channel = Literal["email", "whatsapp"]
PURPOSE = "marketing"
MAX_NAME = 200
MAX_EVIDENCE = 500
MAX_NOTICE = 60
# Clocks differ a little; an event further ahead than this is refused as in the future.
FUTURE_SLACK = timedelta(minutes=5)
# Ways a person records consent for one contact. Imports, unsubscribe links and WhatsApp
# replies record their own.
PERSON_METHODS = ("manual", "form", "double_opt_in")
OPT_OUT_REASON: dict[str, str] = {"email": "unsubscribe", "whatsapp": "whatsapp_opt_out"}


@dataclass(frozen=True)
class ConsentIn:
    channel: str
    status: str
    method: str
    evidence: str
    occurred_at: datetime | None = None
    notice_version: str | None = None


@dataclass(frozen=True)
class ContactIn:
    email: str | None = None
    phone: str | None = None
    name: str | None = None
    tags: tuple[str, ...] = ()
    consent: tuple[ConsentIn, ...] = ()
    default_calling_code: str | None = "91"


@dataclass(frozen=True)
class ChannelState:
    """Whether a contact can be reached on a channel now, and if not, why."""

    channel: str
    reachable: bool
    # no_address, no_consent, opted_out or suppressed; None when reachable.
    why: str | None
    consent: ConsentEvent | None
    suppressed: str | None = None
    # True when a person recorded the stop that put the address on the list ("asked by
    # phone"), not the unsubscribe link: read from the suppression itself, never from the
    # newest consent, which a later opt-in replaces (t2-13).
    suppressed_by_person: bool = False


@dataclass
class Summary:
    total: int
    reachable: dict[str, int]
    tags: dict[str, int] = field(default_factory=dict)


def person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person keeps the brand's contacts")
    return ctx.user_id


def _check(condition: bool, code: str, title: str) -> None:
    if not condition:
        raise ProblemError(422, code, title)


def nfc(text: str) -> str:
    """One form for the same letters: ``Jose\u0301`` (as macOS writes it) is ``José``."""
    return unicodedata.normalize("NFC", text)


def tag_text(value: str) -> str:
    """A tag in its one form: composed (NFC), single spaces, lower case. Python lowers
    ``İ`` to ``i`` and a combining dot above, which shows as a stray dot; it is ``i``."""
    return nfc(nfc(" ".join(value.split())).lower().replace("i\u0307", "i"))


def fold(text: str) -> str:
    """Text for matching, not display: composed, case folded (``ß`` is ``ss``), and ``İ``
    is ``i``. ``_folded`` does the same to a column in SQL."""
    return nfc(nfc(text).casefold().replace("i\u0307", "i"))


def tags_of(values: Iterable[str]) -> list[str]:
    """Lower-case, trimmed, each once, in the order given. A leading ``#`` is dropped: the
    app writes tags with one itself (``#goa``), so ``#Goa`` typed is the tag ``goa``.
    Tags are composed (NFC), so the same word typed on two devices is one tag."""
    tags: list[str] = []
    for value in values:
        tag = tag_text(value).lstrip("#").strip()
        if not tag:
            continue
        _check(len(tag) <= MAX_TAG, "invalid_tag", f"a tag has at most {MAX_TAG} characters")
        if tag not in tags:
            tags.append(tag)
    _check(len(tags) <= MAX_TAGS, "invalid_tag", f"a contact has at most {MAX_TAGS} tags")
    return tags


def _name(value: str | None) -> str | None:
    if value is None:
        return None
    name = nfc(" ".join(value.split()))
    _check(len(name) <= MAX_NAME, "validation_failed", f"a name has at most {MAX_NAME} letters")
    return name or None


def address_column(channel: str) -> Any:
    """The hash a channel reaches a contact by: email, or the phone number for WhatsApp."""
    return Contact.email_hash if channel == "email" else Contact.phone_hash


def _latest(channel: str) -> Any:
    return (
        select(ConsentEvent.status)
        .where(
            ConsentEvent.contact_id == Contact.id,
            ConsentEvent.channel == channel,
            ConsentEvent.purpose == PURPOSE,
        )
        .order_by(
            ConsentEvent.occurred_at.desc(),
            ConsentEvent.recorded_at.desc(),
            ConsentEvent.id.desc(),
        )
        .limit(1)
        .scalar_subquery()
    )


def _suppressed(channel: str) -> ColumnElement[bool]:
    # Not correlated, so Postgres reads the list in force once into a hash (a few
    # thousand rows at most) instead of probing it per contact; the planner misjudged
    # the correlated form into a nested loop over every pair. Neither column is null,
    # so IN has no null surprises (a contact without the address is ruled out on its own).
    return tuple_(Contact.organization_id, address_column(channel)).in_(
        select(Suppression.organization_id, Suppression.address_hash).where(
            Suppression.channel == channel, Suppression.lifted_at.is_(None)
        )
    )


def _opted_in(channel: str, brand_id: UUID) -> ColumnElement[bool]:
    """SQL for "the contact's newest marketing consent on the channel is an opt-in", read
    for the whole brand at once (one sort, then a hash), which is what a count or a list
    over the brand wants; the same rule as ``_latest(channel) == "opted_in"``."""
    newest = (
        select(ConsentEvent.contact_id, ConsentEvent.status)
        .where(
            ConsentEvent.brand_id == brand_id,
            ConsentEvent.channel == channel,
            ConsentEvent.purpose == PURPOSE,
        )
        .order_by(
            ConsentEvent.contact_id,
            ConsentEvent.occurred_at.desc(),
            ConsentEvent.recorded_at.desc(),
            ConsentEvent.id.desc(),
        )
        .ext(distinct_on(ConsentEvent.contact_id))
        .subquery()
    )
    return Contact.id.in_(select(newest.c.contact_id).where(newest.c.status == "opted_in"))


def reachable_clause(channel: str, brand_id: UUID | None = None) -> ColumnElement[bool]:
    """SQL for "this contact can be reached on the channel now" (the three rules above).
    Give ``brand_id`` when the statement reads many of the brand's contacts: consent is
    then read once for the brand instead of once per contact."""
    consented = _latest(channel) == "opted_in" if brand_id is None else _opted_in(channel, brand_id)
    return and_(address_column(channel).is_not(None), consented, ~_suppressed(channel))


def unreachable_clause(channel: str, brand_id: UUID | None = None) -> ColumnElement[bool]:
    """SQL for "this contact cannot be reached on the channel now": no address, a newest
    consent that is not an opt-in (none counts), or a suppressed address. ``brand_id`` as
    for ``reachable_clause``."""
    not_consented = (
        _latest(channel).is_distinct_from("opted_in")
        if brand_id is None
        else ~_opted_in(channel, brand_id)
    )
    return or_(address_column(channel).is_(None), not_consented, _suppressed(channel))


def _consent_row(
    ctx: OrgContext,
    contact: Contact,
    body: ConsentIn,
    now: datetime,
    *,
    methods: Sequence[str],
    source_ref: str | None,
) -> ConsentEvent:
    _check(body.channel in CHANNELS, "validation_failed", "consent is for email or whatsapp")
    _check(body.status in ("opted_in", "opted_out"), "validation_failed", "opted in or out")
    _check(body.method in methods, "validation_failed", f"record it as one of {list(methods)}")
    if body.channel == "email" and contact.email is None:
        raise ProblemError(409, "no_address", "the contact has no email address")
    if body.channel == "whatsapp" and contact.phone is None:
        raise ProblemError(409, "no_address", "the contact has no phone number")
    evidence = " ".join(body.evidence.split())
    notice = (body.notice_version or "").strip() or None
    _check(len(evidence) <= MAX_EVIDENCE, "validation_failed", "evidence is at most 500 letters")
    _check(
        notice is None or len(notice) <= MAX_NOTICE,
        "validation_failed",
        f"a notice version has at most {MAX_NOTICE} characters",
    )
    if body.status == "opted_in" and (not evidence or notice is None):
        raise ProblemError(
            422,
            "consent_evidence_required",
            "an opt-in needs the notice they agreed to and how we know they agreed",
        )
    occurred = body.occurred_at or now
    if occurred.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give when it happened with its time zone")
    if occurred > now + FUTURE_SLACK:
        raise ProblemError(422, "consent_in_future", "consent cannot be dated in the future")
    return ConsentEvent(
        organization_id=ctx.org_id,
        brand_id=contact.brand_id,
        contact_id=contact.id,
        channel=body.channel,
        purpose=PURPOSE,
        status=body.status,
        occurred_at=occurred,
        recorded_at=now,
        notice_version=notice,
        method=body.method,
        evidence=evidence,
        source_ref=source_ref,
        recorded_by=ctx.user_id,
    )


async def record_consent(
    session: AsyncSession,
    ctx: OrgContext,
    contact: Contact,
    body: ConsentIn,
    *,
    methods: Sequence[str] = PERSON_METHODS,
    source_ref: str | None = None,
    audited: bool = True,
) -> ConsentEvent:
    """Appends a consent event. An opt-out also suppresses the address for the whole
    organization on that channel."""
    now = datetime.now(UTC)
    row = _consent_row(ctx, contact, body, now, methods=methods, source_ref=source_ref)
    session.add(row)
    await session.flush()
    if audited:
        await audit.record(
            session,
            ctx,
            "contacts.consent_recorded",
            "contact",
            contact.id,
            {"channel": row.channel, "status": row.status, "method": row.method},
        )
    if row.status == "opted_out":
        address_hash = contact.email_hash if row.channel == "email" else contact.phone_hash
        if address_hash is None:  # _consent_row checked the address; never here
            raise ProblemError(409, "no_address", "the contact has no address on that channel")
        await suppress(
            session,
            ctx,
            row.channel,
            address_hash,
            OPT_OUT_REASON[row.channel],
            f"opt-out recorded ({row.method})",
            contact.brand_id,
        )
    return row


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    body: ContactIn,
    *,
    realm: str = "live",
) -> Contact:
    user = person(ctx)
    email = addresses.parse("email", body.email) if body.email else None
    phone = addresses.parse("phone", body.phone, body.default_calling_code) if body.phone else None
    if email is None and phone is None:
        raise ProblemError(422, "address_required", "give an email address, a phone number or both")
    contact = Contact(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        email=email,
        email_hash=addresses.address_hash(ctx.org_id, "email", email) if email else None,
        phone=phone,
        phone_hash=addresses.address_hash(ctx.org_id, "phone", phone) if phone else None,
        name=_name(body.name),
        tags=tags_of(body.tags),
        source="manual",
        data_realm=realm,
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(contact)
            await session.flush()
    except IntegrityError:
        raise await _exists(session, brand_id, contact) from None
    await audit.record(
        session,
        ctx,
        "contacts.contact_added",
        "contact",
        contact.id,
        {"email": email is not None, "phone": phone is not None, "tags": len(contact.tags)},
    )
    for consent in body.consent:
        await record_consent(session, ctx, contact, consent)
    return contact


async def _exists(session: AsyncSession, brand_id: UUID, new: Contact) -> ProblemError:
    """409 ``contact_exists``, naming the address that clashed and the contact that has it
    (``detail``: ``field``, ``contact_id``, ``name``), so the person can open them."""
    for field_name, column, value in (
        ("email", Contact.email_hash, new.email_hash),
        ("phone", Contact.phone_hash, new.phone_hash),
    ):
        if value is None:
            continue
        found = await session.scalar(
            select(Contact).where(Contact.brand_id == brand_id, column == value)
        )
        if found is not None:
            words = "email address" if field_name == "email" else "phone number"
            return ProblemError(
                409,
                "contact_exists",
                f"the brand already has a contact with this {words}",
                {"field": field_name, "contact_id": str(found.id), "name": found.name},
            )
    return ProblemError(409, "contact_exists", "the brand already has a contact with this address")


async def of_whatsapp_sender(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    wa_id: str,
    name: str | None,
    *,
    realm: str,
) -> Contact | None:
    """The brand's contact with the number a WhatsApp message came from (``wa_id``: digits
    with the country code), made when there is none (``source`` whatsapp, no consent:
    writing to the brand is not consent to marketing). None for a number that cannot be read
    as one. The system makes it, so nobody is its creator."""
    try:
        phone = addresses.phone(f"+{wa_id.lstrip('+')}")
    except addresses.AddressError:
        return None
    phone_hash = addresses.address_hash(ctx.org_id, "phone", phone)
    made = await session.scalar(
        insert(Contact)
        .values(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            phone=phone,
            phone_hash=phone_hash,
            name=(nfc(" ".join((name or "").split()))[:MAX_NAME] or None),
            tags=[],
            source="whatsapp",
            data_realm=realm,
        )
        .on_conflict_do_nothing(
            index_elements=["brand_id", "phone_hash"],
            index_where=Contact.phone_hash.is_not(None),
        )
        .returning(Contact.id)
    )
    if made is not None:
        await audit.record(
            session,
            ctx,
            "contacts.contact_added",
            "contact",
            made,
            {"email": False, "phone": True, "tags": 0, "source": "whatsapp"},
        )
    found: Contact | None = await session.scalar(
        select(Contact).where(Contact.brand_id == brand_id, Contact.phone_hash == phone_hash)
    )
    return found


async def of_form(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    email: str | None,
    phone: str | None,
    name: str | None,
    realm: str,
    tag: str | None = None,
) -> Contact:
    """The brand's contact for addresses a person typed into one of the brand's public
    forms (a quiz), made when there is none (``source`` form). ``email`` and ``phone`` are
    already in their one form (``addresses.parse``). The contact found by its email address
    comes first, then by its phone number; an address it lacks is added only when no other
    contact holds it, and a name it has is never replaced: a stranger could type anyone's
    address. Consent is the caller's to record. The system makes it, so nobody is its
    creator."""
    if email is None and phone is None:
        raise ProblemError(422, "address_required", "give an email address or a phone number")
    email_hash = addresses.address_hash(ctx.org_id, "email", email) if email else None
    phone_hash = addresses.address_hash(ctx.org_id, "phone", phone) if phone else None
    found: Contact | None = None
    for column, value in ((Contact.email_hash, email_hash), (Contact.phone_hash, phone_hash)):
        if value is not None and found is None:
            found = await session.scalar(
                select(Contact)
                .where(Contact.brand_id == brand_id, column == value)
                .with_for_update()
            )
    clean_name = nfc(" ".join((name or "").split()))[:MAX_NAME] or None
    if found is None:
        contact = Contact(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            email=email,
            email_hash=email_hash,
            phone=phone,
            phone_hash=phone_hash,
            name=clean_name,
            tags=tags_of([tag] if tag else []),
            source="form",
            data_realm=realm,
        )
        try:
            async with session.begin_nested():
                session.add(contact)
                await session.flush()
        except IntegrityError:
            # Made by another request a moment ago: use theirs.
            return await of_form(
                session, ctx, brand_id, email=email, phone=phone, name=name, realm=realm, tag=tag
            )
        await audit.record(
            session,
            ctx,
            "contacts.contact_added",
            "contact",
            contact.id,
            {"email": email is not None, "phone": phone is not None, "source": "form"},
        )
        return contact
    changed: list[str] = []
    for field_name, value, hashed, column in (
        ("email", email, email_hash, Contact.email_hash),
        ("phone", phone, phone_hash, Contact.phone_hash),
    ):
        if value is None or getattr(found, field_name) is not None:
            continue
        taken = await session.scalar(
            select(Contact.id).where(Contact.brand_id == brand_id, column == hashed)
        )
        if taken is None:
            setattr(found, field_name, value)
            setattr(found, f"{field_name}_hash", hashed)
            changed.append(field_name)
    if found.name is None and clean_name is not None:
        found.name = clean_name
        changed.append("name")
    if tag and tag_text(tag) not in found.tags and len(found.tags) < MAX_TAGS:
        found.tags = tags_of([*found.tags, tag])
        changed.append("tags")
    if changed:
        await session.flush()
        await audit.record(
            session,
            ctx,
            "contacts.contact_updated",
            "contact",
            found.id,
            {"fields": changed, "source": "form"},
        )
    return found


async def of_ad_lead(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    email: str | None,
    phone: str | None,
    name: str | None,
    realm: str,
) -> Contact | None:
    """The brand's contact with an address a person gave in a form inside an ad, made when
    there is none (``source`` ad_form, no consent: sending the form is not consent to
    marketing; a ticked consent box is recorded by the caller). An existing contact is
    found by phone first, then email, and keeps its own details. None when neither address
    can be read. The system makes it, so nobody is its creator."""
    try:
        read_email = addresses.email(email) if email else None
    except addresses.AddressError:
        read_email = None
    try:
        read_phone = addresses.phone(phone) if phone else None
    except addresses.AddressError:
        read_phone = None
    if read_email is None and read_phone is None:
        return None
    email_hash = addresses.address_hash(ctx.org_id, "email", read_email) if read_email else None
    phone_hash = addresses.address_hash(ctx.org_id, "phone", read_phone) if read_phone else None

    async def found() -> Contact | None:
        for column, value in ((Contact.phone_hash, phone_hash), (Contact.email_hash, email_hash)):
            if value is None:
                continue
            row: Contact | None = await session.scalar(
                select(Contact).where(Contact.brand_id == brand_id, column == value)
            )
            if row is not None:
                return row
        return None

    known = await found()
    if known is not None:
        return known
    made = await session.scalar(
        insert(Contact)
        .values(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            email=read_email,
            email_hash=email_hash,
            phone=read_phone,
            phone_hash=phone_hash,
            name=(nfc(" ".join((name or "").split()))[:MAX_NAME] or None),
            tags=[],
            source="ad_form",
            data_realm=realm,
        )
        # Made by another read at the same moment: found below.
        .on_conflict_do_nothing()
        .returning(Contact.id)
    )
    if made is not None:
        await audit.record(
            session,
            ctx,
            "contacts.contact_added",
            "contact",
            made,
            {
                "email": read_email is not None,
                "phone": read_phone is not None,
                "tags": 0,
                "source": "ad_form",
            },
        )
    return await found()


async def get(session: AsyncSession, brand_id: UUID, contact_id: UUID) -> Contact:
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.brand_id != brand_id:
        raise not_found("contact")
    return contact


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    contact: Contact,
    *,
    name: str | None = None,
    tags: Sequence[str] | None = None,
) -> Contact:
    """Name and tags only: a contact's addresses do not change (add another contact)."""
    person(ctx)
    changed: list[str] = []
    if name is not None and _name(name) != contact.name:
        contact.name = _name(name)
        changed.append("name")
    if tags is not None:
        new_tags = tags_of(tags)
        if new_tags != contact.tags:
            contact.tags = new_tags
            changed.append("tags")
    if changed:
        await session.flush()
        await audit.record(
            session, ctx, "contacts.contact_updated", "contact", contact.id, {"fields": changed}
        )
    return contact


async def history(session: AsyncSession, contact: Contact) -> list[ConsentEvent]:
    rows = await session.scalars(
        select(ConsentEvent)
        .where(ConsentEvent.contact_id == contact.id)
        .order_by(
            ConsentEvent.occurred_at.desc(),
            ConsentEvent.recorded_at.desc(),
            ConsentEvent.id.desc(),
        )
    )
    return list(rows)


async def current_consent(
    session: AsyncSession, contact_ids: Sequence[UUID], channel: str
) -> dict[UUID, ConsentEvent]:
    """Each contact's newest consent event for the channel (marketing)."""
    if not contact_ids:
        return {}
    rows = await session.scalars(
        select(ConsentEvent)
        .where(
            ConsentEvent.contact_id.in_(contact_ids),
            ConsentEvent.channel == channel,
            ConsentEvent.purpose == PURPOSE,
        )
        .order_by(
            ConsentEvent.contact_id,
            ConsentEvent.occurred_at.desc(),
            ConsentEvent.recorded_at.desc(),
            ConsentEvent.id.desc(),
        )
        .ext(distinct_on(ConsentEvent.contact_id))
    )
    return {row.contact_id: row for row in rows}


def stopped_by_person(reason: str, source: str) -> bool:
    """Whether an email suppression came from an opt-out a person recorded (by phone, in
    person), not from the unsubscribe link. Its reason stays ``unsubscribe``; the source
    names how it was recorded."""
    return (
        reason == OPT_OUT_REASON["email"]
        and source.startswith("opt-out recorded (")
        and source != "opt-out recorded (unsubscribe)"
    )


async def _suppressions(
    session: AsyncSession, channel: str, hashes: Iterable[str]
) -> dict[str, tuple[str, str]]:
    wanted = list(set(hashes))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Suppression.address_hash, Suppression.reason, Suppression.source).where(
            Suppression.channel == channel,
            Suppression.address_hash.in_(wanted),
            Suppression.lifted_at.is_(None),
        )
    )
    return {address_hash: (reason, source) for address_hash, reason, source in rows}


async def suppressed(session: AsyncSession, channel: str, hashes: Iterable[str]) -> dict[str, str]:
    """The suppression reason of each of these address hashes that is suppressed."""
    wanted = list(set(hashes))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Suppression.address_hash, Suppression.reason).where(
            Suppression.channel == channel,
            Suppression.address_hash.in_(wanted),
            Suppression.lifted_at.is_(None),
        )
    )
    return {address_hash: reason for address_hash, reason in rows}


async def states(
    session: AsyncSession, contacts: Sequence[Contact]
) -> dict[UUID, dict[str, ChannelState]]:
    """Each contact's state on each channel, read in a few queries."""
    out: dict[UUID, dict[str, ChannelState]] = {c.id: {} for c in contacts}
    ids = [c.id for c in contacts]
    for channel in CHANNELS:
        consent = await current_consent(session, ids, channel)
        hashes = {c.id: c.email_hash if channel == "email" else c.phone_hash for c in contacts}
        blocked = await _suppressions(session, channel, (h for h in hashes.values() if h))
        for contact in contacts:
            address_hash = hashes[contact.id]
            event = consent.get(contact.id)
            block = blocked.get(address_hash) if address_hash else None
            reason = block[0] if block else None
            why: str | None
            if address_hash is None:
                why = "no_address"
            elif reason is not None:
                why = "suppressed"
            elif event is None:
                why = "no_consent"
            elif event.status != "opted_in":
                why = "opted_out"
            else:
                why = None
            out[contact.id][channel] = ChannelState(
                channel,
                why is None,
                why,
                event,
                reason,
                block is not None and stopped_by_person(*block),
            )
    return out


async def find(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    query: str,
    default_calling_code: str | None = "91",
) -> Contact | None:
    """The brand's contact with exactly this email address or phone number; a number
    without a country code takes ``default_calling_code`` (the organization's country's)."""
    text = query.strip()
    kind: addresses.Kind = "email" if "@" in text else "phone"
    try:
        value = (
            addresses.email(text)
            if kind == "email"
            else addresses.phone(text, default_calling_code)
        )
    except addresses.AddressError:
        return None
    column = Contact.email_hash if kind == "email" else Contact.phone_hash
    found: Contact | None = await session.scalar(
        select(Contact).where(
            Contact.brand_id == brand_id,
            column == addresses.address_hash(ctx.org_id, kind, value),
        )
    )
    return found


@dataclass(frozen=True)
class Filter:
    """Which of the brand's contacts a list, a count, an export or a bulk change covers.

    ``q``: part of a name or an email address, or four or more digits of a phone number,
    case ignored. ``reachable_on``: only contacts that channel can reach now;
    ``unreachable_on``: only contacts it cannot (no address, no consent, opted out or
    suppressed). ``realm``: only live or only sample (demo) contacts; None: both."""

    q: str | None = None
    tag: str | None = None
    reachable_on: str | None = None
    unreachable_on: str | None = None
    realm: str | None = None

    def narrows(self) -> bool:
        return bool((self.q or "").strip() or (self.tag or "").strip()) or bool(
            self.reachable_on or self.unreachable_on
        )


MAX_QUERY = 320
# Characters a phone number may be written with; a query of only these is also read as
# digits of the number.
_PHONE_CHARS = re.compile(r"^[0-9+()\-. ]+$")
MIN_PHONE_DIGITS = 4


def _like(text: str) -> str:
    """``%text%`` for LIKE, with the wildcards in the text taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _folded(column: Any) -> Any:
    """SQL for :func:`fold` of a column: composed, lower case, ``ß`` as ``ss`` and ``İ`` as
    ``i``, so names saved before they were composed are found too."""
    lowered = func.lower(func.normalize(column, literal_column("NFC")))
    return func.replace(func.replace(lowered, "ß", "ss"), "i\u0307", "i")


def search_clause(query: str) -> ColumnElement[bool] | None:
    """SQL for "the name or email has this text, or the phone number these digits"; None
    for an empty query. Letters match in any case and in either Unicode form (``José``
    typed finds ``Jose\u0301``; ``strasse`` finds ``Straße``; ``İstanbul`` finds
    ``ISTANBUL``)."""
    text = " ".join(query.split()).lower()[:MAX_QUERY]
    if not text:
        return None
    pattern = _like(text)
    folded = _like(fold(text))
    clauses: list[ColumnElement[bool]] = [
        Contact.email.ilike(pattern, escape="\\"),
        Contact.name.ilike(pattern, escape="\\"),
        _folded(Contact.name).like(folded, escape="\\"),
    ]
    # Numbers are kept as +<country code><number>, so a trunk 0 or an international 00
    # written in front (09845012345, 0091 98450 12345) is not among the kept digits.
    digits = re.sub(r"[^0-9]", "", text).lstrip("0")
    if _PHONE_CHARS.match(text) and len(digits) >= MIN_PHONE_DIGITS:
        clauses.append(Contact.phone.like(f"%{digits}%"))
    return or_(*clauses)


def filtered(stmt: Any, brand_id: UUID, where: Filter) -> Any:
    stmt = stmt.where(Contact.brand_id == brand_id)
    if where.tag and where.tag.strip():
        stmt = stmt.where(Contact.tags.contains([tag_text(where.tag)]))
    if where.q:
        found = search_clause(where.q)
        if found is not None:
            stmt = stmt.where(found)
    if where.reachable_on is not None:
        stmt = stmt.where(reachable_clause(where.reachable_on, brand_id))
    if where.unreachable_on is not None:
        stmt = stmt.where(unreachable_clause(where.unreachable_on, brand_id))
    if where.realm is not None:
        stmt = stmt.where(Contact.data_realm == where.realm)
    return stmt


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    tag: str | None = None,
    reachable_on: str | None = None,
    where: Filter | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Contact]:
    """Newest first. ``reachable_on``: only contacts that can be reached on that channel."""
    where = where or Filter(tag=tag, reachable_on=reachable_on)
    stmt = filtered(select(Contact), brand_id, where)
    rows = await session.scalars(
        stmt.order_by(Contact.created_at.desc(), Contact.id.desc()).limit(limit).offset(offset)
    )
    return list(rows)


async def counted(session: AsyncSession, brand_id: UUID, where: Filter) -> int:
    """How many of the brand's contacts the filter covers."""
    found = await session.scalar(
        filtered(select(func.count()).select_from(Contact), brand_id, where)
    )
    return int(found or 0)


async def reachable_ids(
    session: AsyncSession,
    brand_id: UUID,
    channel: str,
    tags: Sequence[str] = (),
    *,
    realm: str | None = None,
    only: Sequence[UUID] | None = None,
) -> list[UUID]:
    """Contacts a send may go to now (of one realm, when given: a send through a demo
    account goes to demo contacts only; of ``only``, when given); each batch checks them
    again."""
    # A short list of ids reads each one's consent; the whole brand reads it at once.
    whole = brand_id if only is None else None
    stmt = select(Contact.id).where(Contact.brand_id == brand_id, reachable_clause(channel, whole))
    if only is not None:
        stmt = stmt.where(Contact.id.in_(list(only)))
    if tags:
        stmt = stmt.where(Contact.tags.overlap(list(tags)))
    if realm is not None:
        stmt = stmt.where(Contact.data_realm == realm)
    return list(await session.scalars(stmt.order_by(Contact.id)))


async def held_by_live_contact(session: AsyncSession, channel: str, address_hash: str) -> bool:
    """Whether a live contact of the organization has this address: what a simulated
    provider reports must not suppress it."""
    column = Contact.email_hash if channel == "email" else Contact.phone_hash
    found = await session.scalar(
        select(Contact.id).where(column == address_hash, Contact.data_realm == "live").limit(1)
    )
    return found is not None


async def still_reachable(
    session: AsyncSession, channel: str, contact_ids: Sequence[UUID]
) -> set[UUID]:
    """Which of these contacts can be reached on the channel now (read before each batch)."""
    if not contact_ids:
        return set()
    rows = await session.scalars(
        select(Contact.id).where(Contact.id.in_(list(contact_ids)), reachable_clause(channel))
    )
    return set(rows)


async def summary(session: AsyncSession, brand_id: UUID, realm: str = "live") -> Summary:
    """Counts of one data realm, live unless asked: sample (demo) contacts never add to
    live counts, and are counted apart. One pass over the realm's contacts."""
    mine = and_(Contact.brand_id == brand_id, Contact.data_realm == realm)
    counts = [func.count().filter(reachable_clause(c, brand_id)) for c in CHANNELS]
    row = (await session.execute(select(func.count(), *counts).where(mine))).one()
    reachable = {channel: int(row[i + 1]) for i, channel in enumerate(CHANNELS)}
    tag = func.unnest(Contact.tags).label("tag")
    tagged = select(tag).where(mine).subquery()
    rows = await session.execute(
        select(tagged.c.tag, func.count())
        .group_by(tagged.c.tag)
        .order_by(func.count().desc(), tagged.c.tag)
        .limit(100)
    )
    return Summary(int(row[0]), reachable, {t: n for t, n in rows})


async def suppress(
    session: AsyncSession,
    ctx: OrgContext,
    channel: str,
    address_hash: str,
    reason: str,
    source: str,
    brand_id: UUID | None,
) -> bool:
    """Adds the address to the organization's suppression list; True when it was not on it
    already (the first reason is kept)."""
    inserted = await session.scalar(
        insert(Suppression)
        .values(
            organization_id=ctx.org_id,
            channel=channel,
            address_hash=address_hash,
            reason=reason,
            source=source[:200],
            brand_id=brand_id,
            created_by=ctx.user_id,
        )
        .on_conflict_do_nothing(
            index_elements=["organization_id", "channel", "address_hash"],
            index_where=Suppression.lifted_at.is_(None),
        )
        .returning(Suppression.id)
    )
    if inserted is None:
        return False
    await audit.record(
        session,
        ctx,
        "contacts.suppressed",
        "suppression",
        inserted,
        {"channel": channel, "reason": reason},
    )
    return True


async def suppress_address(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    channel: Channel,
    value: str,
    note: str,
    default_calling_code: str | None = "91",
) -> bool:
    """A person suppresses an address by hand, whether or not it is a contact."""
    person(ctx)
    kind: addresses.Kind = "email" if channel == "email" else "phone"
    address = addresses.parse(kind, value, default_calling_code)
    note = " ".join(note.split())
    _check(0 < len(note) <= 180, "validation_failed", "say why, in at most 180 letters")
    return await suppress(
        session,
        ctx,
        channel,
        addresses.address_hash(ctx.org_id, kind, address),
        "manual",
        f"manual: {note}",
        brand_id,
    )


async def suppressions(
    session: AsyncSession, brand_id: UUID, *, limit: int = 100, offset: int = 0
) -> list[tuple[Suppression, Contact | None]]:
    """The organization's suppression list, newest first, each with the brand's contact
    that has the address, when there is one (the list keeps hashes only)."""
    rows = await session.execute(
        select(Suppression, Contact)
        .outerjoin(
            Contact,
            and_(
                Contact.brand_id == brand_id,
                or_(
                    and_(
                        Suppression.channel == "email",
                        Contact.email_hash == Suppression.address_hash,
                    ),
                    and_(
                        Suppression.channel == "whatsapp",
                        Contact.phone_hash == Suppression.address_hash,
                    ),
                ),
            ),
        )
        .where(Suppression.lifted_at.is_(None))
        .order_by(Suppression.created_at.desc(), Suppression.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [(s, c) for s, c in rows]


# Reasons a person may lift. A hard bounce is the mail server saying the address does not
# exist, and a complaint is the customer reporting spam: lifting either would harm the
# sender's standing, so both stay.
LIFTABLE = ("unsubscribe", "whatsapp_opt_out", "manual")
MIN_PROOF = 10


async def lift_suppression(
    session: AsyncSession, ctx: OrgContext, suppression_id: UUID, note: str
) -> Suppression:
    """A person takes an address off the do-not-contact list, with a note of proof (the
    customer wrote again asking to hear from the brand, say). The row is kept with who lifted
    it, when and why. Lifting only removes the block: the customer's consent is unchanged, so
    marketing reaches them again only once they agree again (their own opt-in, recorded as
    consent). 404 ``not_found``; 409 ``already_lifted``, ``not_liftable``; 422
    ``validation_failed`` (a note of at least 10 and at most 500 letters)."""
    person(ctx)
    note = " ".join(note.split())
    _check(
        MIN_PROOF <= len(note) <= 500,
        "validation_failed",
        "say what shows the customer wants to hear from you again, in 10 to 500 letters",
    )
    row = await session.scalar(
        select(Suppression).where(Suppression.id == suppression_id).with_for_update()
    )
    if row is None:
        raise ProblemError(404, "not_found", "no such entry on the do-not-contact list")
    if row.lifted_at is not None:
        raise ProblemError(409, "already_lifted", "this entry was taken off the list already")
    if row.reason not in LIFTABLE:
        raise ProblemError(
            409,
            "not_liftable",
            "a bounced address or a spam complaint stays on the list",
        )
    row.lifted_at = datetime.now(UTC)
    row.lifted_by = ctx.user_id
    row.lift_note = note
    await session.flush()
    await audit.record(
        session,
        ctx,
        "contacts.suppression_lifted",
        "suppression",
        row.id,
        {"channel": row.channel, "reason": row.reason, "note": note},
    )
    return row


@dataclass(frozen=True)
class Rejoined:
    lifted: bool  # an opt-out entry on the do-not-contact list was lifted
    agreed: bool  # their yes stands (recorded again now, or never taken back)


async def rejoin(
    session: AsyncSession,
    ctx: OrgContext,
    contact: Contact,
    channel: str,
    method: str,
    evidence: str,
    *,
    source_ref: str | None = None,
    occurred_at: datetime | None = None,
) -> Rejoined:
    """The customer takes back their own stop (owner, 2026-12-23: "They can add themselves
    again"): START on WhatsApp, or "Subscribe me again" on the email unsubscribe page. Their
    own word is the proof, so no person is needed. It lifts the entry that their opt-out put
    on the do-not-contact list (a person's entry, a bounce or a spam complaint stays), and,
    when they had agreed before, records that agreement again, under the same privacy notice
    they agreed to then. With no earlier agreement they are off the list but still wait for
    an opt-in: nothing in this message showed them a notice. Doing it again changes
    nothing.

    ``occurred_at`` is when they asked (a WhatsApp message's time); a request older than
    their newest opt-out changes nothing, so a START that arrives after a later STOP never
    turns them back on (t3-5)."""
    _check(method in ("resubscribe", "whatsapp_start"), "validation_failed", "a customer's own way")
    address_hash = contact.email_hash if channel == "email" else contact.phone_hash
    if address_hash is None:
        raise ProblemError(409, "no_address", "the contact has no address on that channel")
    now = datetime.now(UTC)
    evidence = " ".join(evidence.split())[:MAX_EVIDENCE]
    if occurred_at is not None:
        newest = (await current_consent(session, [contact.id], channel)).get(contact.id)
        if newest is not None and newest.status == "opted_out" and newest.occurred_at > occurred_at:
            return Rejoined(False, False)
    row = await session.scalar(
        select(Suppression)
        .where(
            Suppression.channel == channel,
            Suppression.address_hash == address_hash,
            Suppression.lifted_at.is_(None),
        )
        .with_for_update()
    )
    lifted = False
    if row is not None:
        if row.reason != OPT_OUT_REASON[channel]:
            # Not theirs to take back: a person, a bounce or a complaint put it there.
            return Rejoined(False, False)
        row.lifted_at = now
        row.lift_note = f"The customer rejoined: {evidence}"[:500]
        lifted = True
        await audit.record(
            session,
            ctx,
            "contacts.suppression_lifted",
            "suppression",
            row.id,
            {"channel": channel, "reason": row.reason, "by": "customer", "method": method},
        )
    current = (await current_consent(session, [contact.id], channel)).get(contact.id)
    if current is not None and current.status == "opted_in":
        await session.flush()
        return Rejoined(lifted, True)
    earlier = await session.scalar(
        select(ConsentEvent)
        .where(
            ConsentEvent.contact_id == contact.id,
            ConsentEvent.channel == channel,
            ConsentEvent.purpose == PURPOSE,
            ConsentEvent.status == "opted_in",
            ConsentEvent.notice_version.is_not(None),
        )
        .order_by(ConsentEvent.occurred_at.desc(), ConsentEvent.recorded_at.desc())
        .limit(1)
    )
    if earlier is None:
        await session.flush()
        return Rejoined(lifted, False)
    await record_consent(
        session,
        ctx,
        contact,
        ConsentIn(
            channel=channel,
            status="opted_in",
            method=method,
            evidence=evidence,
            occurred_at=occurred_at,
            notice_version=earlier.notice_version,
        ),
        methods=(method,),
        source_ref=source_ref,
    )
    return Rejoined(lifted, True)


MAX_BULK_IDS = 500
MAX_BULK = 10_000


@dataclass(frozen=True)
class Retagged:
    matched: int
    changed: int
    unchanged: int
    # Contacts left as they were: they would have had more than MAX_TAGS tags.
    too_many_tags: int
    # Ids given that are not the brand's contacts.
    not_found: int


async def retag(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    add: Sequence[str] = (),
    remove: Sequence[str] = (),
    ids: Sequence[UUID] | None = None,
    where: Filter | None = None,
) -> Retagged:
    """Adds and removes tags on many contacts at once: the ones named by ``ids`` (at most
    500), or every contact ``where`` covers (at most 10,000; 413 ``too_many_contacts``
    beyond). A tag both added and removed is refused. A contact that would pass 20 tags is
    left as it was and counted. Each changed contact gets its own audit event, and one
    event says what the whole change did."""
    person(ctx)
    added = tags_of(add)
    removed = tags_of(remove)
    _check(bool(added or removed), "validation_failed", "name a tag to add or to remove")
    both = set(added) & set(removed)
    _check(not both, "validation_failed", "a tag cannot be added and removed at once")
    if (ids is None) == (where is None):
        raise ProblemError(422, "validation_failed", "name the contacts, or the filter they match")
    stmt = select(Contact).where(Contact.brand_id == brand_id)
    wanted: list[UUID] = []
    if ids is not None:
        wanted = list(dict.fromkeys(ids))
        _check(
            0 < len(wanted) <= MAX_BULK_IDS,
            "validation_failed",
            f"name from 1 to {MAX_BULK_IDS} contacts",
        )
        stmt = stmt.where(Contact.id.in_(wanted))
    elif where is not None:
        stmt = filtered(stmt, brand_id, where)
        total = await counted(session, brand_id, where)
        if total > MAX_BULK:
            raise ProblemError(
                413,
                "too_many_contacts",
                f"{total} contacts match; change at most {MAX_BULK:,} at once (narrow the search)",
            )
    rows = list(await session.scalars(stmt.order_by(Contact.id).with_for_update(of=Contact)))
    changed: list[Contact] = []
    unchanged = too_many = 0
    gone = set(removed)
    for contact in rows:
        kept = [t for t in contact.tags if t not in gone]
        new_tags = kept + [t for t in added if t not in kept]
        if len(new_tags) > MAX_TAGS:
            too_many += 1
            continue
        if new_tags == contact.tags:
            unchanged += 1
            continue
        contact.tags = new_tags
        changed.append(contact)
    await session.flush()
    result = Retagged(
        matched=len(rows),
        changed=len(changed),
        unchanged=unchanged,
        too_many_tags=too_many,
        not_found=len(wanted) - len(rows) if ids is not None else 0,
    )
    for contact in changed:
        await audit.record(
            session,
            ctx,
            "contacts.contact_updated",
            "contact",
            contact.id,
            {"fields": ["tags"], "bulk": True},
        )
    await audit.record(
        session,
        ctx,
        "contacts.tags_changed",
        "brand",
        brand_id,
        {
            "added": added,
            "removed": removed,
            "by": "ids" if ids is not None else "filter",
            "matched": result.matched,
            "changed": result.changed,
            "too_many_tags": result.too_many_tags,
        },
    )
    return result
