"""Notes on a draft. Reading needs ``brand.read``. A person who may write or approve
content (``creative.write`` or ``content.approve``) comments on a field of master content
or of a channel adaptation still being written or checked, or suggests a change to a
passage of it. ``creative.write`` applies suggestions, which writes a new version from the
draft, or answers a note instead. The note's writer, or ``content.approve``, sets a note
aside or opens it again. The service decides (``mos.creative.draft_notes``)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.creative import draft_notes as svc
from mos.creative import note_runs
from mos.creative.models import MAX_NOTE_TEXT, MAX_OPEN_NOTES, DraftNote, DraftNoteRun

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["draft notes"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Subject = Literal["master_content", "channel_adaptation"]
Kind = Literal["comment", "suggestion"]
Status = Literal["open", "applied", "answered", "dismissed"]
Actor = Literal["user", "agent", "system"]


class DraftNoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Subject
    subject_id: UUID = Field(description="The version the note is written on.")
    field: str = Field(
        max_length=60,
        description="A text of the version: concept, headline, core_message, body or cta "
        "for master content; a copy field for an adaptation, list items as ``field[i]``.",
    )
    kind: Kind
    quote: str | None = Field(
        default=None,
        max_length=MAX_NOTE_TEXT,
        description="The exact passage the note is about. A suggestion needs it, and it "
        "must be in the field exactly once.",
    )
    replacement: str | None = Field(
        default=None,
        max_length=svc.MAX_REPLACEMENT,
        description="Suggestions only: the text to put in place of the passage; empty "
        "removes the passage.",
    )
    body: str | None = Field(
        default=None,
        max_length=MAX_NOTE_TEXT,
        description="The comment, or why the change is suggested (optional for a suggestion).",
    )


class DraftNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    subject_type: Subject
    brief_id: UUID
    channel: str | None
    format: str | None
    made_on_id: UUID = Field(description="The version it was written on.")
    made_on_version: int
    field: str
    kind: Kind
    quote: str | None
    replacement: str | None
    body: str | None
    status: Status
    author_user_id: UUID
    reply: str | None
    replied_at: datetime | None
    replied_by_type: Actor | None
    replied_by_id: UUID | None = Field(description="A person, or the agent run that answered.")
    resolved_at: datetime | None
    resolved_by_type: Actor | None
    resolved_by_id: UUID | None
    applied_in_id: UUID | None = Field(description="The version that carries the change.")
    fits: bool | None = Field(
        default=None,
        description="Listing only: whether this open suggestion's passage is in the listed "
        "version's field exactly once, so it can be applied to it.",
    )
    created_at: datetime
    updated_at: datetime


class NoteRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    subject_type: Subject
    version_id: UUID = Field(description="The draft it was asked on.")
    note_ids: list[UUID]
    status: Literal["requested", "working", "done", "failed"]
    result_version_id: UUID | None = Field(
        description="The version written from its changes, sent for checks."
    )
    outcome: dict[str, str] = Field(
        description="Per note id: applied, answered, or left with the reason."
    )
    reason: str | None = Field(description="Why it failed; nothing changed then.")
    agent_execution_id: UUID | None
    requested_by: UUID
    created_at: datetime
    finished_at: datetime | None


class NoteRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Subject
    subject_id: UUID = Field(description="The draft whose open notes the AI handles.")


class DraftNotesOut(BaseModel):
    subject_type: Subject
    subject_id: UUID
    version: int
    status: str = Field(description="The listed version's status; suggestions apply to a draft.")
    open: int = Field(description=f"Open notes on this content (at most {MAX_OPEN_NOTES}).")
    notes: list[DraftNoteOut] = Field(description="Oldest first, across versions.")
    ai_can_handle: bool = Field(
        description="Whether the AI note editor has an active version, so it can be asked."
    )
    runs: list[NoteRunOut] = Field(description="The newest asks for the AI to handle notes.")


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Subject
    subject_id: UUID = Field(description="The draft version to apply the suggestions to.")
    note_ids: list[UUID] = Field(
        min_length=1, max_length=MAX_OPEN_NOTES, description="Open suggestions, applied in order."
    )


class AppliedOut(BaseModel):
    subject_type: Subject
    subject_id: UUID = Field(description="The new version, a draft, that carries the changes.")
    version: int
    notes: list[DraftNoteOut]


class ReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply: str = Field(min_length=1, max_length=MAX_NOTE_TEXT)


class SettleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["dismissed", "open"]


def _out(row: DraftNote, fits: bool | None = None) -> DraftNoteOut:
    out = DraftNoteOut.model_validate(row)
    out.fits = fits
    return out


@router.get("/draft-notes", response_model=DraftNotesOut)
async def list_draft_notes(
    subject_type: Subject, subject_id: UUID, s: Read, maker: Maker
) -> DraftNotesOut:
    """The notes on the content the version belongs to (the brief's master content, or one
    channel format of it), oldest first."""
    async with tenant_session(s.ctx, maker) as session:
        version = await svc.version_of(session, s.brand_id, subject_type, subject_id)
        texts = svc.texts_of(version)
        rows = await svc.listed(session, version)
        return DraftNotesOut(
            subject_type=subject_type,
            subject_id=version.id,
            version=version.version,
            status=version.status,
            open=sum(1 for n in rows if n.status == "open"),
            notes=[
                _out(
                    n, svc.fits(n, texts) if n.kind == "suggestion" and n.status == "open" else None
                )
                for n in rows
            ],
            ai_can_handle=note_runs.editor_active(),
            runs=[NoteRunOut.model_validate(r) for r in await note_runs.listed(session, version)],
        )


@router.post("/draft-notes", response_model=DraftNoteOut, status_code=201)
async def add_draft_note(body: DraftNoteIn, s: Read, maker: Maker) -> DraftNoteOut:
    """A comment or a suggested change on a version being written or checked; 409
    ``version_closed`` or ``too_many_notes``, 422 ``unknown_field``, ``quote_not_found``,
    ``quote_ambiguous`` (a suggestion's passage is in the text more than once),
    ``suggestion_incomplete``, ``nothing_changes`` or ``comment_required``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.add(
            session,
            s.ctx,
            s.brand_id,
            body.subject_type,
            body.subject_id,
            field=body.field,
            kind=body.kind,
            quote=body.quote,
            replacement=body.replacement,
            body=body.body,
        )
        await session.refresh(row)
        return _out(row)


@router.post("/draft-notes/apply", response_model=AppliedOut, status_code=201)
async def apply_draft_notes(body: ApplyIn, s: Read, maker: Maker) -> AppliedOut:
    """Writes a new draft version with the suggestions applied (``creative.write``); the
    person applying is its author. 409 ``version_not_draft``, ``not_an_open_suggestion`` or
    ``quote_gone`` (the text changed; ``detail`` names the notes), and whatever the new
    version itself breaks (422 ``over_format_limit``; nothing is cut)."""
    async with tenant_session(s.ctx, maker) as session:
        new, notes = await svc.apply(
            session, s.ctx, s.brand_id, body.subject_type, body.subject_id, body.note_ids
        )
        for note in notes:
            await session.refresh(note)
        return AppliedOut(
            subject_type=body.subject_type,
            subject_id=new.id,
            version=new.version,
            notes=[_out(n) for n in notes],
        )


@router.post("/draft-notes/{note_id}/reply", response_model=DraftNoteOut)
async def answer_draft_note(note_id: UUID, body: ReplyIn, s: Read, maker: Maker) -> DraftNoteOut:
    """The writer's answer in place of a change (``creative.write``); 409 ``note_settled``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.answer(session, s.ctx, s.brand_id, note_id, body.reply)
        await session.refresh(row)
        return _out(row)


@router.post("/draft-notes/{note_id}/status", response_model=DraftNoteOut)
async def settle_draft_note(note_id: UUID, body: SettleIn, s: Read, maker: Maker) -> DraftNoteOut:
    """Sets a note aside or opens it again: the person who wrote it, or
    ``content.approve``; 409 ``invalid_transition``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await svc.settle(session, s.ctx, s.brand_id, note_id, body.status)
        await session.refresh(row)
        return _out(row)


@router.post("/draft-notes/runs", response_model=NoteRunOut, status_code=202)
async def ask_ai_to_handle_notes(body: NoteRunIn, s: Read, maker: Maker) -> NoteRunOut:
    """A person who writes (``creative.write``) asks the AI note editor to handle the open
    notes on a draft: it accepts suggestions, changes passages for comments or answers; its
    changes become a new version in its run's name, sent for checks (it never approves).
    409 ``editor_unavailable`` (no active version of the editor), ``version_not_draft``,
    ``no_open_notes`` or ``notes_in_progress``. The workflow
    starts from the outbox event; read the result with ``GET /draft-notes``."""
    async with tenant_session(s.ctx, maker) as session:
        row: DraftNoteRun = await note_runs.ask(
            session, s.ctx, s.brand_id, body.subject_type, body.subject_id
        )
        await session.refresh(row)
        return NoteRunOut.model_validate(row)
