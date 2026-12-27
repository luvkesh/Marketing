"""Importing contacts from a CSV file (backlog 6.5.1).

Columns (header row, any order, case ignored): ``email``, ``phone``, ``name``, ``tags``
(separated by ``;`` or ``|``), ``email_opt_in_at`` and ``whatsapp_opt_in_at`` (when the
person opted in: a date, or a date and time; without a time zone it is read in the brand's
time zone, as order dates are),
``consent_evidence`` (how we know: the form, the checkbox, the event) and
``notice_version`` (the privacy notice they agreed to; the file's own notice version is
used when the column is empty). Other columns are ignored and named in the result.

A row's opt-in becomes a consent event only with its evidence and a notice version. Rows
without them are still imported, but the contact cannot be reached until someone records
consent. Nothing in a file can remove consent or lift a suppression: an address on the
suppression list stays suppressed whatever the file says. A row that cannot be read is
skipped and named by its line; nothing else in the file is affected by it.

Importing the same file twice changes nothing the second time, and neither does importing
the app's own export: an opt-in is not recorded again when the contact's current consent on
that channel is already an opt-in from that time or later, however it was recorded.

The counts add up to the file's rows: each contact the file names is added, updated or
unchanged once, a row naming a contact an earlier row of the file named is ``repeated``
(merged into that contact), and a row that cannot be used is skipped and listed.
"""

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, tzinfo
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.contacts import addresses, service
from mos.contacts.models import CHANNELS, MAX_TAGS, ConsentEvent, Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.timezones import known_zone

MAX_BYTES = 2_000_000
MAX_ROWS = 10_000
MAX_PROBLEMS = 100
COLUMNS = (
    "email",
    "phone",
    "name",
    "tags",
    "email_opt_in_at",
    "whatsapp_opt_in_at",
    "consent_evidence",
    "notice_version",
)
_CHUNK = 1_000


@dataclass(frozen=True)
class RowProblem:
    line: int
    reason: str


@dataclass
class ImportResult:
    import_id: UUID
    rows: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    # Rows naming a contact an earlier row of the same file named: merged into it.
    repeated: int = 0
    # New opt-ins recorded, by channel.
    consented: dict[str, int] = field(default_factory=lambda: dict.fromkeys(CHANNELS, 0))
    # Rows with an opt-in date but no evidence or notice: imported, not reachable.
    without_evidence: int = 0
    # Rows whose address is on the suppression list: imported, not reachable there.
    suppressed: int = 0
    invalid: list[RowProblem] = field(default_factory=list)
    invalid_count: int = 0
    ignored_columns: list[str] = field(default_factory=list)


@dataclass
class _Row:
    line: int
    email: str | None
    phone: str | None
    name: str | None
    tags: list[str]
    # channel -> when they opted in, when the row has evidence for it.
    opt_ins: dict[str, datetime]
    missing_evidence: bool
    evidence: str
    notice: str | None


def _when(value: str, zone: tzinfo = UTC) -> datetime:
    """A date (midnight) or a time; without a zone of its own it is read in ``zone``."""
    text = value.strip()
    try:
        if len(text) == 10:
            found = datetime.combine(date.fromisoformat(text), time(0), zone)
        else:
            found = datetime.fromisoformat(text)
    except ValueError:
        raise addresses.AddressError(f"{text[:40]!r} is not a date (use 2026-03-01)") from None
    return (found if found.tzinfo is not None else found.replace(tzinfo=zone)).astimezone(UTC)


def _parse(
    line: int,
    raw: dict[str, str],
    *,
    notice_version: str | None,
    extra_tags: Sequence[str],
    calling_code: str | None,
    now: datetime,
    zone: tzinfo = UTC,
) -> _Row:
    def cell(name: str) -> str:
        value = (raw.get(name) or "").strip()
        # An export guards formula-like cells with a leading ' (mos.contacts.export).
        if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@"):
            value = value[1:]
        return value

    email = addresses.email(cell("email")) if cell("email") else None
    phone = addresses.phone(cell("phone"), calling_code) if cell("phone") else None
    if email is None and phone is None:
        raise addresses.AddressError("the row has no email address or phone number")
    name = service.nfc(" ".join(cell("name").split()))[: service.MAX_NAME] or None
    try:
        tags = service.tags_of(
            # Commas too: the app's tag boxes say "comma separated", and a sheet typed
            # that way became one long tag nobody could remove.
            [*re.split(r"[;|,]", cell("tags")), *extra_tags],
        )
    except ProblemError as exc:
        raise addresses.AddressError(exc.title) from None
    evidence = " ".join(cell("consent_evidence").split())[: service.MAX_EVIDENCE]
    notice = (cell("notice_version") or notice_version or "").strip()[: service.MAX_NOTICE]
    opt_ins: dict[str, datetime] = {}
    missing = False
    for channel in CHANNELS:
        value = cell(f"{channel}_opt_in_at")
        if not value:
            continue
        if channel == "email" and email is None:
            raise addresses.AddressError("an email opt-in needs an email address")
        if channel == "whatsapp" and phone is None:
            raise addresses.AddressError("a WhatsApp opt-in needs a phone number")
        when = _when(value, zone)
        if when > now + service.FUTURE_SLACK:
            raise addresses.AddressError("an opt-in cannot be dated in the future")
        if evidence and notice:
            opt_ins[channel] = when
        else:
            missing = True
    return _Row(line, email, phone, name, tags, opt_ins, missing, evidence, notice or None)


REAL_TAKEN = "a real contact has this address, and sample contacts never change real ones"
SAMPLE_TAKEN = (
    "a sample contact has this address; sample and real contacts are kept apart, so it is "
    "not made real"
)


async def _existing(
    session: AsyncSession, brand_id: UUID, email_hashes: set[str], phone_hashes: set[str]
) -> list[Contact]:
    found: dict[UUID, Contact] = {}
    emails, phones = sorted(email_hashes), sorted(phone_hashes)
    for start in range(0, max(len(emails), len(phones)), _CHUNK):
        some_emails = emails[start : start + _CHUNK]
        some_phones = phones[start : start + _CHUNK]
        rows = await session.scalars(
            select(Contact).where(
                Contact.brand_id == brand_id,
                or_(Contact.email_hash.in_(some_emails), Contact.phone_hash.in_(some_phones)),
            )
        )
        found.update({c.id: c for c in rows})
    return list(found.values())


async def _imported_opt_ins(
    session: AsyncSession, contact_ids: Sequence[UUID]
) -> set[tuple[UUID, str, datetime]]:
    """Opt-ins earlier imports recorded, so the same file twice records them once."""
    seen: set[tuple[UUID, str, datetime]] = set()
    ids = list(contact_ids)
    for start in range(0, len(ids), _CHUNK):
        rows = await session.execute(
            select(ConsentEvent.contact_id, ConsentEvent.channel, ConsentEvent.occurred_at).where(
                ConsentEvent.contact_id.in_(ids[start : start + _CHUNK]),
                ConsentEvent.status == "opted_in",
                ConsentEvent.method == "import",
            )
        )
        seen.update((contact_id, channel, when) for contact_id, channel, when in rows)
    return seen


def _read(text: str) -> tuple[list[tuple[int, dict[str, str]]], list[str]]:
    if len(text.encode()) > MAX_BYTES:
        raise ProblemError(413, "file_too_large", f"a file has at most {MAX_BYTES} bytes")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿"), newline=""))
    written = [(name or "").strip() for name in (reader.fieldnames or [])]
    header = [name.lower() for name in written]
    if "email" not in header and "phone" not in header:
        raise ProblemError(
            422, "address_column_required", "the file needs an email or a phone column"
        )
    reader.fieldnames = header
    rows: list[tuple[int, dict[str, str]]] = []
    try:
        for raw in reader:
            if len(rows) >= MAX_ROWS:
                raise ProblemError(413, "too_many_rows", f"a file has at most {MAX_ROWS} rows")
            if not any((v or "").strip() for k, v in raw.items() if isinstance(v, str)):
                continue
            rows.append((reader.line_num, {k: v for k, v in raw.items() if isinstance(v, str)}))
    except csv.Error as exc:
        raise ProblemError(422, "unreadable_file", f"line {reader.line_num}: {exc}") from None
    # Named as the file wrote them ("City"), each once.
    ignored = sorted(
        {name for name in written if name and name.lower() not in COLUMNS}, key=str.lower
    )
    return rows, ignored


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    text: str,
    *,
    notice_version: str | None = None,
    tags: Sequence[str] = (),
    default_calling_code: str | None = "91",
    realm: str = "live",
    time_zone: str = "UTC",
) -> ImportResult:
    """New contacts get ``realm``. A row only changes a contact of the same realm: a row
    whose address a contact of the other realm has is refused (``REAL_TAKEN``,
    ``SAMPLE_TAKEN``). Dates and times without a zone are read in ``time_zone`` (the
    brand's)."""
    user = service.person(ctx)
    zone = known_zone(time_zone)
    extra_tags = service.tags_of(tags)
    if default_calling_code is not None and not addresses.CALLING_CODE.fullmatch(
        default_calling_code
    ):
        raise ProblemError(422, "validation_failed", "a calling code has 1 to 3 digits")
    raw_rows, ignored = _read(text)
    now = datetime.now(UTC)
    result = ImportResult(import_id=uuid7(), rows=len(raw_rows), ignored_columns=ignored)

    def problem(line: int, reason: str) -> None:
        result.invalid_count += 1
        if len(result.invalid) < MAX_PROBLEMS:
            result.invalid.append(RowProblem(line, reason))

    rows: list[_Row] = []
    for line, raw in raw_rows:
        try:
            rows.append(
                _parse(
                    line,
                    raw,
                    notice_version=notice_version,
                    extra_tags=extra_tags,
                    calling_code=default_calling_code,
                    now=now,
                    zone=zone,
                )
            )
        except addresses.AddressError as exc:
            problem(line, str(exc))

    def email_hash(value: str) -> str:
        return addresses.address_hash(ctx.org_id, "email", value)

    def phone_hash(value: str) -> str:
        return addresses.address_hash(ctx.org_id, "phone", value)

    existing = await _existing(
        session,
        brand_id,
        {email_hash(r.email) for r in rows if r.email},
        {phone_hash(r.phone) for r in rows if r.phone},
    )
    by_email = {c.email_hash: c for c in existing if c.email_hash}
    by_phone = {c.phone_hash: c for c in existing if c.phone_hash}
    imported = await _imported_opt_ins(session, [c.id for c in existing])
    # Since when each contact has been opted in on each channel, when that is their current
    # consent: an opt-in in the file from then or earlier is already on record.
    opted_since: dict[tuple[UUID, str], datetime] = {}
    for channel in CHANNELS:
        current = await service.current_consent(session, [c.id for c in existing], channel)
        for contact_id, event in current.items():
            if event.status == "opted_in":
                opted_since[(contact_id, channel)] = event.occurred_at
    seen: set[UUID] = set()
    created: set[UUID] = set()
    touched: set[UUID] = set()
    consents: list[ConsentEvent] = []
    row_contacts: list[Contact] = []

    for row in rows:
        e_hash = email_hash(row.email) if row.email else None
        p_hash = phone_hash(row.phone) if row.phone else None
        by_e = by_email.get(e_hash) if e_hash else None
        by_p = by_phone.get(p_hash) if p_hash else None
        if by_e is not None and by_p is not None and by_e is not by_p:
            problem(row.line, "its email address and phone number belong to two contacts")
            continue
        contact = by_e or by_p
        if contact is not None and contact.data_realm != realm:
            # Sample (demo) data never touches real rows, and a real person's details and
            # consent never go into the sample realm (rule 8), as adding one contact refuses.
            problem(row.line, REAL_TAKEN if contact.data_realm == "live" else SAMPLE_TAKEN)
            continue
        if contact is not None and (
            (row.email and contact.email and contact.email_hash != e_hash)
            or (row.phone and contact.phone and contact.phone_hash != p_hash)
        ):
            problem(row.line, "it gives another address for a contact the brand already has")
            continue
        changed = False
        if contact is None:
            contact = Contact(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=brand_id,
                email=row.email,
                email_hash=e_hash,
                phone=row.phone,
                phone_hash=p_hash,
                name=row.name,
                tags=row.tags[:MAX_TAGS],
                source="import",
                data_realm=realm,
                created_by=user,
            )
            session.add(contact)
            created.add(contact.id)
        else:
            if row.name and not contact.name:
                contact.name, changed = row.name, True
            if row.email and contact.email is None and e_hash not in by_email:
                contact.email, contact.email_hash, changed = row.email, e_hash, True
            if row.phone and contact.phone is None and p_hash not in by_phone:
                contact.phone, contact.phone_hash, changed = row.phone, p_hash, True
            merged = list(dict.fromkeys([*contact.tags, *row.tags]))
            if merged != contact.tags:
                if len(merged) > MAX_TAGS:
                    problem(row.line, f"the contact would have more than {MAX_TAGS} tags")
                    continue
                contact.tags, changed = merged, True
        if contact.email_hash:
            by_email[contact.email_hash] = contact
        if contact.phone_hash:
            by_phone[contact.phone_hash] = contact
        for channel, when in row.opt_ins.items():
            key = (contact.id, channel, when)
            since = opted_since.get((contact.id, channel))
            if key in imported or (since is not None and since >= when):
                continue
            imported.add(key)
            consents.append(
                ConsentEvent(
                    organization_id=ctx.org_id,
                    brand_id=brand_id,
                    contact_id=contact.id,
                    channel=channel,
                    purpose=service.PURPOSE,
                    status="opted_in",
                    occurred_at=when,
                    recorded_at=now,
                    notice_version=row.notice,
                    method="import",
                    evidence=row.evidence,
                    source_ref=f"import:{result.import_id}",
                    recorded_by=user,
                )
            )
            result.consented[channel] += 1
            changed = True
        if row.missing_evidence:
            result.without_evidence += 1
        if changed and contact.id not in created:
            touched.add(contact.id)
        if contact.id in seen:
            result.repeated += 1
        seen.add(contact.id)
        row_contacts.append(contact)

    try:
        async with session.begin_nested():
            await session.flush()
            session.add_all(consents)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "import_conflict", "these contacts changed while the file was read; try again"
        ) from None

    result.created = len(created)
    result.updated = len(touched)
    result.unchanged = len(seen - created - touched)
    blocked_email = await service.suppressed(
        session, "email", (c.email_hash for c in row_contacts if c.email_hash)
    )
    blocked_phone = await service.suppressed(
        session, "whatsapp", (c.phone_hash for c in row_contacts if c.phone_hash)
    )
    result.suppressed = sum(
        1
        for c in row_contacts
        if (c.email_hash in blocked_email) or (c.phone_hash in blocked_phone)
    )
    await audit.record(
        session,
        ctx,
        "contacts.imported",
        "contact_import",
        result.import_id,
        {
            "rows": result.rows,
            "created": result.created,
            "updated": result.updated,
            "unchanged": result.unchanged,
            "repeated": result.repeated,
            "consented": result.consented,
            "without_evidence": result.without_evidence,
            "suppressed": result.suppressed,
            "invalid": result.invalid_count,
        },
    )
    return result
