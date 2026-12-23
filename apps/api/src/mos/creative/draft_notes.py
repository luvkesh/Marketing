"""Notes on a draft: a reviewer comments on a field of master content or of a channel
adaptation, or suggests a change to it, instead of rejecting the version with one note.

- A note is written on a version still being written or checked (``draft``, ``in_qa``), by
  a person who may write or approve content. A suggestion quotes the exact passage of one
  field and gives the text to put in its place; the passage must be in the field once, so
  it is never guessed where a change goes.
- Notes belong to the content (the brief's master content, or one channel format of it),
  not to one version: they stay open until a version carries them, the writer answers, or
  a person sets them aside.
- Applying is plain text replacement, in code. Versions never change, so applying writes a
  new version from the draft, in the name of whoever applies (a person or an agent run),
  who is then its author and cannot approve it. The format's limits and the content's own
  rules apply to the new version as to any other; nothing is cut.
- The writer may answer a note instead (``answered``); the person who wrote the note, or
  anyone who may approve, sets it aside or opens it again.
- Deciding on the content (approved or rejected) closes what is still open.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import adaptations, master, media
from mos.creative.models import (
    MAX_NOTE_TEXT,
    MAX_OPEN_NOTES,
    NOTE_KINDS,
    NOTE_SUBJECTS,
    ChannelAdaptation,
    DraftNote,
    MasterContent,
)

Version = MasterContent | ChannelAdaptation
WRITE: Final = "creative.write"
APPROVE: Final = "content.approve"
OPEN_VERSION: Final = ("draft", "in_qa")
MASTER_FIELDS: Final = ("concept", "headline", "core_message", "body", "cta")
MAX_REPLACEMENT: Final = 20_000
# What each text of a main version may hold (master_content's columns, the write form's
# limits); the call to action may be empty.
MASTER_LIMITS: Final = {
    "concept": 2_000,
    "headline": 200,
    "core_message": 1_000,
    "body": 20_000,
    "cta": 200,
}
MASTER_REQUIRED: Final = frozenset({"concept", "headline", "core_message", "body"})
_ITEM: Final = re.compile(r"^(?P<name>[a-z_]+)\[(?P<index>\d+)\]$")


def _may(ctx: OrgContext, *needed: str) -> bool:
    return any(p in ctx.permissions for p in needed)


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person writes and settles notes")
    return ctx.actor_id


async def version_of(
    session: AsyncSession,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    *,
    lock: bool = False,
) -> Version:
    if subject_type not in NOTE_SUBJECTS:
        raise ProblemError(
            422, "no_notes", "notes are for master content and adaptations", list(NOTE_SUBJECTS)
        )
    model = MasterContent if subject_type == "master_content" else ChannelAdaptation
    row: Version | None = await session.get(model, subject_id, with_for_update=lock)
    if row is None or row.brand_id != brand_id:
        raise not_found(subject_type.replace("_", " "))
    return row


def texts_of(version: Version) -> dict[str, str]:
    """The version's text by field, list items as ``field[i]``."""
    if isinstance(version, ChannelAdaptation):
        return dict(media.copy_texts(version.copy))
    pairs = {name: getattr(version, name) for name in MASTER_FIELDS}
    return {name: text for name, text in pairs.items() if text}


def _line(version: Version) -> tuple[ColumnElement[bool], ...]:
    """What picks the notes of the content a version belongs to."""
    if isinstance(version, ChannelAdaptation):
        return (
            DraftNote.brief_id == version.brief_id,
            DraftNote.subject_type == "channel_adaptation",
            DraftNote.channel == version.channel,
            DraftNote.format == version.format,
        )
    return (DraftNote.brief_id == version.brief_id, DraftNote.subject_type == "master_content")


async def listed(session: AsyncSession, version: Version) -> list[DraftNote]:
    """The notes on the version's content, oldest first."""
    rows = await session.scalars(
        select(DraftNote)
        .where(DraftNote.brand_id == version.brand_id, *_line(version))
        .order_by(DraftNote.created_at, DraftNote.id)
    )
    return list(rows)


def fits(note: DraftNote, texts: dict[str, str]) -> bool:
    """Whether an open suggestion can be applied to this text: its passage is in the field
    exactly once."""
    return (
        note.kind == "suggestion"
        and note.status == "open"
        and note.quote is not None
        and texts.get(note.field, "").count(note.quote) == 1
    )


async def get(
    session: AsyncSession, brand_id: UUID, note_id: UUID, *, lock: bool = False
) -> DraftNote:
    row = await session.get(DraftNote, note_id, with_for_update=lock)
    if row is None or row.brand_id != brand_id:
        raise not_found("note")
    return row


def _clean(value: str | None, limit: int) -> str | None:
    if value is None or not value.strip():
        return None
    if len(value) > limit:
        raise ProblemError(422, "note_too_long", f"at most {limit} characters")
    return value


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    *,
    field: str,
    kind: str,
    quote: str | None = None,
    replacement: str | None = None,
    body: str | None = None,
) -> DraftNote:
    """A comment on a field of the version, or a suggested change to a passage of it."""
    who = _person(ctx)
    if not _may(ctx, WRITE, APPROVE):
        raise ProblemError(403, "forbidden", f"needs {WRITE} or {APPROVE}")
    if kind not in NOTE_KINDS:
        raise ProblemError(422, "unknown_kind", "a note is a comment or a suggestion")
    version = await version_of(session, brand_id, subject_type, subject_id)
    if version.status not in OPEN_VERSION:
        raise ProblemError(
            409, "version_closed", "notes are written on a version still being written or checked"
        )
    texts = texts_of(version)
    if field not in texts:
        raise ProblemError(422, "unknown_field", "this version has no such text", sorted(texts))
    body = _clean(body, MAX_NOTE_TEXT)
    quote = quote if quote else None  # kept as written: it must match the text exactly
    if quote is not None and len(quote) > MAX_NOTE_TEXT:
        raise ProblemError(422, "note_too_long", f"quote at most {MAX_NOTE_TEXT} characters")
    if kind == "suggestion":
        if quote is None or replacement is None:
            raise ProblemError(
                422, "suggestion_incomplete", "quote the passage and give the text to replace it"
            )
        if len(replacement) > MAX_REPLACEMENT:
            raise ProblemError(422, "note_too_long", "the replacement is too long to keep")
        if replacement == quote:
            raise ProblemError(422, "nothing_changes", "the replacement is the same text")
        if texts[field].count(quote) == 1:
            check_fits(version, {**texts, field: texts[field].replace(quote, replacement)})
    else:
        if replacement is not None:
            raise ProblemError(422, "comment_changes_nothing", "a comment has no replacement")
        if body is None:
            raise ProblemError(422, "comment_required", "write the comment")
    if quote is not None:
        found = texts[field].count(quote)
        if found == 0:
            raise ProblemError(422, "quote_not_found", "the passage quoted is not in this text")
        if found > 1 and kind == "suggestion":
            raise ProblemError(
                422,
                "quote_ambiguous",
                f"the passage is in this text {found} times; quote more words around it",
            )
    open_notes = await session.scalar(
        select(func.count(DraftNote.id)).where(
            DraftNote.brand_id == brand_id, *_line(version), DraftNote.status == "open"
        )
    )
    if (open_notes or 0) >= MAX_OPEN_NOTES:
        raise ProblemError(
            409, "too_many_notes", f"at most {MAX_OPEN_NOTES} open notes; settle some first"
        )
    adaptation = version if isinstance(version, ChannelAdaptation) else None
    row = DraftNote(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        brief_id=version.brief_id,
        channel=adaptation.channel if adaptation else None,
        format=adaptation.format if adaptation else None,
        made_on_id=version.id,
        made_on_version=version.version,
        field=field,
        kind=kind,
        quote=quote,
        replacement=replacement if kind == "suggestion" else None,
        body=body,
        status="open",
        author_user_id=who,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "draft_note.added",
        "draft_note",
        row.id,
        {
            "brand_id": str(brand_id),
            "subject_type": subject_type,
            "subject_id": str(version.id),
            "version": version.version,
            "field": field,
            "kind": kind,
        },
    )
    return row


def check_fits(version: Version, texts: dict[str, str]) -> None:
    """Refuses texts a main version cannot hold: one over its field's limit
    (``field_too_long``) or a required one left empty (``field_empty``), with the field and
    its limit, so a suggestion is refused in words instead of failing when it is saved.
    Channel versions are held to their format's limits when the version is written."""
    if not isinstance(version, MasterContent):
        return
    for name, limit in MASTER_LIMITS.items():
        text = texts.get(name, "")
        if len(text) > limit:
            raise ProblemError(
                422,
                "field_too_long",
                f"{name.replace('_', ' ')} would be {len(text)} characters; at most {limit}",
                {"field": name, "limit": limit, "length": len(text)},
            )
        if name in MASTER_REQUIRED and name in texts and not text.strip():
            raise ProblemError(
                422,
                "field_empty",
                f"{name.replace('_', ' ')} would be empty",
                {"field": name},
            )


def _replaced(texts: dict[str, str], notes: Sequence[DraftNote]) -> dict[str, str]:
    """The texts with each suggestion's passage replaced, in the order given. A passage
    that is no longer in its field exactly once refuses the lot."""
    out = dict(texts)
    gone = []
    for note in notes:
        current = out.get(note.field)
        if current is None or note.quote is None or current.count(note.quote) != 1:
            gone.append(str(note.id))
            continue
        out[note.field] = current.replace(note.quote, note.replacement or "")
    if gone:
        raise ProblemError(
            409,
            "quote_gone",
            "the text changed since these were suggested; the passage is no longer there once",
            gone,
        )
    return out


def _copy(version: ChannelAdaptation, texts: dict[str, str]) -> dict[str, str | list[str]]:
    """The adaptation's copy with the changed texts put back where they were."""
    out: dict[str, str | list[str]] = {}
    for name, value in version.copy.items():
        if isinstance(value, list):
            out[name] = [texts.get(f"{name}[{i}]", str(v)) for i, v in enumerate(value)]
        else:
            out[name] = texts.get(name, str(value))
    return out


async def write_version(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, version: Version, texts: dict[str, str]
) -> Version:
    """A new version of the draft with these texts and everything else as it was, in the
    name of ``ctx`` (a person or an agent run), under the content's own rules."""
    check_fits(version, texts)
    if isinstance(version, ChannelAdaptation):
        return await adaptations.create(
            session,
            ctx,
            brand_id,
            version.master_content_id,
            channel=version.channel,
            format=version.format,
            mode=version.mode,
            copy=_copy(version, texts),
            asset_version_ids=list(version.asset_version_ids),
            based_on_id=version.id,
        )
    return await master.create(
        session,
        ctx,
        brand_id,
        version.brief_id,
        master.Content(
            concept=texts.get("concept", ""),
            headline=texts.get("headline", ""),
            core_message=texts.get("core_message", ""),
            body=texts.get("body", ""),
            claim_ids=tuple(version.claim_ids),
            cta=texts.get("cta", ""),
        ),
        based_on_id=version.id,
    )


def mark_applied(notes: Sequence[DraftNote], new: Version, ctx: OrgContext) -> None:
    now = datetime.now(UTC)
    for note in notes:
        note.status, note.applied_in_id = "applied", new.id
        note.resolved_at, note.resolved_by_type, note.resolved_by_id = (
            now,
            ctx.actor_type,
            ctx.actor_id,
        )


async def apply(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    subject_type: str,
    subject_id: UUID,
    note_ids: Sequence[UUID],
) -> tuple[Version, list[DraftNote]]:
    """Writes a new version of the draft with the suggestions applied, in the order given,
    in the name of whoever applies (``creative.write``; a person or an agent run)."""
    if not _may(ctx, WRITE):
        raise ProblemError(403, "forbidden", f"needs {WRITE}")
    if not note_ids or len(set(note_ids)) != len(note_ids):
        raise ProblemError(422, "notes_required", "name each suggestion to apply once")
    version = await version_of(session, brand_id, subject_type, subject_id, lock=True)
    if version.status != "draft":
        raise ProblemError(
            409,
            "version_not_draft",
            "suggestions are applied to a draft; take the version back to draft first",
            {"status": version.status},
        )
    rows = await session.scalars(
        select(DraftNote)
        .where(DraftNote.brand_id == brand_id, *_line(version), DraftNote.id.in_(list(note_ids)))
        .with_for_update()
    )
    by_id = {n.id: n for n in rows}
    missing = [str(i) for i in note_ids if i not in by_id]
    if missing:
        raise ProblemError(404, "not_found", "no such note on this content", missing)
    notes = [by_id[i] for i in note_ids]
    unfit = [str(n.id) for n in notes if n.kind != "suggestion" or n.status != "open"]
    if unfit:
        raise ProblemError(409, "not_an_open_suggestion", "only open suggestions apply", unfit)

    new = await write_version(session, ctx, brand_id, version, _replaced(texts_of(version), notes))
    mark_applied(notes, new, ctx)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "draft_note.applied",
        subject_type,
        new.id,
        {
            "brand_id": str(brand_id),
            "from_version": version.version,
            "version": new.version,
            "note_ids": [str(n.id) for n in notes],
        },
    )
    return new, notes


async def answer(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, note_id: UUID, reply: str
) -> DraftNote:
    """The writer's answer to an open note, in place of a change (``creative.write``; a
    person or an agent run). Answering again replaces the answer."""
    if ctx.actor_type not in ("user", "agent") or ctx.actor_id is None:
        raise ProblemError(403, "author_required", "a person or an agent answers a note")
    if not _may(ctx, WRITE):
        raise ProblemError(403, "forbidden", f"needs {WRITE}")
    text = _clean(reply, MAX_NOTE_TEXT)
    if text is None:
        raise ProblemError(422, "reply_required", "write the answer")
    note = await get(session, brand_id, note_id, lock=True)
    if note.status not in ("open", "answered"):
        raise ProblemError(409, "note_settled", f"this note is {note.status}")
    note.status, note.reply = "answered", text.strip()
    note.replied_at, note.replied_by_type, note.replied_by_id = (
        datetime.now(UTC),
        ctx.actor_type,
        ctx.actor_id,
    )
    await session.flush()
    await audit.record(
        session, ctx, "draft_note.answered", "draft_note", note.id, {"brand_id": str(brand_id)}
    )
    return note


async def settle(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, note_id: UUID, status: str
) -> DraftNote:
    """Sets a note aside (``dismissed``) or opens it again (``open``): the person who wrote
    it, or anyone who may approve content."""
    who = _person(ctx)
    note = await get(session, brand_id, note_id, lock=True)
    if who != note.author_user_id and not _may(ctx, APPROVE):
        raise ProblemError(403, "forbidden", f"your own notes, or needs {APPROVE}")
    if status == "dismissed":
        allowed = ("open", "answered")
    elif status == "open":
        allowed = ("answered", "dismissed")
    else:
        raise ProblemError(422, "unknown_status", "set a note aside or open it again")
    if note.status not in allowed:
        raise ProblemError(
            409, "invalid_transition", f"a note {note.status} cannot become {status}"
        )
    before = note.status
    note.status = status
    if status == "dismissed":
        note.resolved_at, note.resolved_by_type, note.resolved_by_id = (
            datetime.now(UTC),
            "user",
            who,
        )
    else:
        note.resolved_at = note.resolved_by_type = note.resolved_by_id = None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "draft_note.dismissed" if status == "dismissed" else "draft_note.reopened",
        "draft_note",
        note.id,
        {"brand_id": str(brand_id), "from": before},
    )
    return note


async def close(session: AsyncSession, ctx: OrgContext, version: Version) -> int:
    """The content was decided: what is still open or answered is set aside, in the
    decider's name. Returns how many."""
    rows = list(
        await session.scalars(
            select(DraftNote)
            .where(
                DraftNote.brand_id == version.brand_id,
                *_line(version),
                DraftNote.status.in_(("open", "answered")),
            )
            .with_for_update()
        )
    )
    if not rows:
        return 0
    now = datetime.now(UTC)
    by = ctx.actor_type if ctx.actor_type in ("user", "agent") else "system"
    for note in rows:
        note.status = "dismissed"
        note.resolved_at, note.resolved_by_type, note.resolved_by_id = now, by, ctx.actor_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "draft_note.closed",
        "master_content" if isinstance(version, MasterContent) else "channel_adaptation",
        version.id,
        {
            "brand_id": str(version.brand_id),
            "status": version.status,
            "note_ids": [str(n.id) for n in rows],
        },
    )
    return len(rows)
