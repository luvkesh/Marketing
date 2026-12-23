"""Exporting a brand's contacts to a CSV file.

The file has the import's columns first (``email``, ``phone``, ``name``, ``tags``,
``email_opt_in_at``, ``whatsapp_opt_in_at``, ``consent_evidence``, ``notice_version``), so it
can be imported again, then what the app knows about each contact now: ``email_status``,
``whatsapp_status`` (in words: can be reached, no consent, opted out, on the do-not-contact
list, no address), ``source``, ``data_realm`` and ``added_at``. An import ignores those.

An opt-in date and its evidence are written only for a channel whose newest consent is an
opt-in. When the two channels' opt-ins name different notices, ``notice_version`` is left
empty and the evidence names both, so importing the file again never pins one channel's
agreement on the other: those rows come back without evidence and unreachable until
someone records consent.

A cell starting with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return gets a leading
``'`` so a spreadsheet never runs it as a formula (a phone number in its ``+`` form is left
alone: digits only, it cannot be one). The import strips that ``'`` again.

Exporting people's details is audited (``contacts.exported``: how many rows and whether a
filter narrowed them, never an address).
"""

import csv
import io
import re
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.contacts import service
from mos.contacts.imports import COLUMNS
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError

MAX_ROWS = 50_000
_BATCH = 1_000
EXTRA_COLUMNS = ("email_status", "whatsapp_status", "source", "data_realm", "added_at")
HEADER = (*COLUMNS, *EXTRA_COLUMNS)
STATUS_WORDS = {
    None: "can be reached",
    "no_address": "no address",
    "no_consent": "no consent",
    "opted_out": "opted out",
    "suppressed": "on the do-not-contact list",
}
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_PHONE = re.compile(r"^\+[1-9][0-9]{6,14}$")


def safe_cell(value: str) -> str:
    """The value, with a leading ``'`` when a spreadsheet could read it as a formula."""
    if value.startswith(_FORMULA_START) and not _PHONE.match(value):
        return f"'{value}"
    return value


def _iso(value: datetime, zone: ZoneInfo | None = None) -> str:
    """ISO 8601 with its offset, in the brand's zone when given (``+05:30`` in India)."""
    return (value.astimezone(zone) if zone is not None else value).isoformat(timespec="seconds")


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def row_of(
    contact: Contact, states: dict[str, service.ChannelState], zone: ZoneInfo | None = None
) -> list[str]:
    opted: dict[str, tuple[datetime, str, str | None]] = {}
    for channel in ("email", "whatsapp"):
        state = states[channel]
        event = state.consent
        if event is not None and event.status == "opted_in":
            opted[channel] = (event.occurred_at, event.evidence, event.notice_version)
    notices = {notice for _, _, notice in opted.values()}
    if len(notices) == 1:
        (notice,) = notices
        evidences = list(dict.fromkeys(evidence for _, evidence, _ in opted.values()))
        evidence = "; ".join(evidences)
    else:
        notice = None
        evidence = "; ".join(
            f"{'WhatsApp' if channel == 'whatsapp' else 'email'}: {ev} (notice {nv})"
            for channel, (_, ev, nv) in opted.items()
        )
    cells = [
        contact.email or "",
        contact.phone or "",
        contact.name or "",
        ";".join(contact.tags),
        _iso(opted["email"][0], zone) if "email" in opted else "",
        _iso(opted["whatsapp"][0], zone) if "whatsapp" in opted else "",
        evidence,
        notice or "",
        STATUS_WORDS[states["email"].why],
        STATUS_WORDS[states["whatsapp"].why],
        contact.source,
        contact.data_realm,
        _iso(contact.created_at, zone),
    ]
    return [safe_cell(c) for c in cells]


async def export(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    where: service.Filter,
    *,
    time_zone: str = "UTC",
) -> tuple[str, int]:
    """The CSV text and how many contacts it has, newest first, times in ``time_zone`` (the
    brand's) with their offset. 413 ``too_many_contacts`` beyond 50,000 (narrow the
    search)."""
    service.person(ctx)
    zone = _zone(time_zone)
    total = await service.counted(session, brand_id, where)
    if total > MAX_ROWS:
        raise ProblemError(
            413,
            "too_many_contacts",
            f"{total} contacts match; export at most {MAX_ROWS:,} at once (narrow the search)",
        )
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(HEADER)
    written = 0
    after: tuple[datetime, UUID] | None = None
    while True:
        stmt = service.filtered(select(Contact), brand_id, where)
        if after is not None:
            stmt = stmt.where(
                (Contact.created_at < after[0])
                | ((Contact.created_at == after[0]) & (Contact.id < after[1]))
            )
        rows = list(
            await session.scalars(
                stmt.order_by(Contact.created_at.desc(), Contact.id.desc()).limit(_BATCH)
            )
        )
        if not rows:
            break
        states = await service.states(session, rows)
        for contact in rows:
            writer.writerow(row_of(contact, states[contact.id], zone))
        written += len(rows)
        after = (rows[-1].created_at, rows[-1].id)
        if written >= MAX_ROWS or len(rows) < _BATCH:
            break
    await audit.record(
        session,
        ctx,
        "contacts.exported",
        "brand",
        brand_id,
        {"rows": written, "filtered": where.narrows()},
    )
    return out.getvalue(), written
