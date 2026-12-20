"""The AI handles the notes on a draft (backlog R.1.3).

A person who writes asks (``ask``) on a draft with open notes. The ``DraftNotes`` workflow
starts from the outbox event and gives the note editor the draft's texts, the claims it may
use and the open notes. For each note the agent accepts a suggestion as the reviewer wrote
it, names passages to change for a comment, or answers without changing anything.

What it may change is decided here, in code: only exact passages of the draft, each in its
field exactly once when its turn comes, are replaced; a note whose passage is no longer
there is left open. The changes become one new version in the run's name (so its author is
the agent, and any person who may approve can decide on it), under the content's own rules:
a version the format or the content refuses fails the run and nothing changes. The new
version is sent for checks; the agent never approves anything.
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    CopyClaim,
    NoteAnswers,
    NoteField,
    NotesRequest,
    ReviewerNote,
)
from mos.agents.models import AgentExecution
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import adaptations, claims, draft_notes, formats, master
from mos.creative.models import (
    OPEN_NOTE_RUN,
    ChannelAdaptation,
    DraftNote,
    DraftNoteRun,
    MasterContent,
)
from mos.outbox import service as outbox
from mos.tenancy.models import Brand

EDITOR: Final = "d4.note_editor"
ANSWERS_CONTRACT: Final = "creative.note_answers@1"
REQUESTED: Final = "creative.note_run_requested"
DRAFT_MOVED: Final = (
    "The draft changed while the notes were being read. Ask again on the newest draft."
)
GONE: Final = "left: the words to change were no longer in the text exactly once"
SETTLED: Final = "left: the note was settled meanwhile"
_WRITE: Final = frozenset({"creative.write"})


def editor_active() -> bool:
    """Whether the note editor has an active version (it needs a passing evaluation)."""
    return registry().get(EDITOR) is not None


def _line(version: draft_notes.Version) -> tuple[UUID, str | None, str | None]:
    if isinstance(version, ChannelAdaptation):
        return version.brief_id, version.channel, version.format
    return version.brief_id, None, None


async def listed(
    session: AsyncSession, version: draft_notes.Version, limit: int = 5
) -> list[DraftNoteRun]:
    """The asks on the version's content, newest first."""
    brief_id, channel, format = _line(version)
    rows = await session.scalars(
        select(DraftNoteRun)
        .where(
            DraftNoteRun.brand_id == version.brand_id,
            DraftNoteRun.brief_id == brief_id,
            DraftNoteRun.channel.is_not_distinct_from(channel),
            DraftNoteRun.format.is_not_distinct_from(format),
        )
        .order_by(DraftNoteRun.created_at.desc(), DraftNoteRun.id.desc())
        .limit(limit)
    )
    return list(rows)


async def ask(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, subject_type: str, subject_id: UUID
) -> DraftNoteRun:
    """A person who writes asks the AI to handle the draft's open notes."""
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person asks the AI to handle notes")
    if draft_notes.WRITE not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"needs {draft_notes.WRITE}")
    if not editor_active():
        raise ProblemError(409, "editor_unavailable", "the AI note editor is not switched on yet")
    version = await draft_notes.version_of(session, brand_id, subject_type, subject_id, lock=True)
    if version.status != "draft":
        raise ProblemError(
            409,
            "version_not_draft",
            "notes are handled on a draft; take the version back to draft first",
            {"status": version.status},
        )
    notes = [n for n in await draft_notes.listed(session, version) if n.status == "open"]
    if not notes:
        raise ProblemError(409, "no_open_notes", "there are no open notes on this draft")
    busy = next((r for r in await listed(session, version) if r.status in OPEN_NOTE_RUN), None)
    if busy is not None:
        raise ProblemError(
            409,
            "notes_in_progress",
            "the AI is already handling these notes",
            {"run_id": str(busy.id)},
        )
    brief_id, channel, format = _line(version)
    row = DraftNoteRun(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        subject_type=subject_type,
        brief_id=brief_id,
        channel=channel,
        format=format,
        version_id=version.id,
        note_ids=[n.id for n in notes],
        status="requested",
        requested_by=ctx.actor_id,
        outcome={},
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(brand_id),
        "subject_type": subject_type,
        "subject_id": str(version.id),
        "notes": len(notes),
    }
    await audit.record(session, ctx, "draft_note_run.requested", "draft_note_run", row.id, data)
    await outbox.emit(session, ctx, REQUESTED, "draft_note_run", row.id, data, brand_id=brand_id)
    return row


async def _locked(session: AsyncSession, run_id: UUID) -> DraftNoteRun:
    row = await session.get(DraftNoteRun, run_id, with_for_update=True)
    if row is None:
        raise not_found("note run")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, instance_id: UUID
) -> DraftNoteRun:
    row = await _locked(session, run_id)
    if row.status != "requested":
        return row
    row.status, row.workflow_instance_id = "working", instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "draft_note_run.started",
        "draft_note_run",
        row.id,
        {"workflow_instance_id": str(instance_id)},
    )
    return row


async def _notes(session: AsyncSession, row: DraftNoteRun) -> list[DraftNote]:
    """The run's notes in the order the agent was given them (n1, n2, ...)."""
    found = {
        n.id: n
        for n in await session.scalars(
            select(DraftNote).where(
                DraftNote.brand_id == row.brand_id, DraftNote.id.in_(row.note_ids)
            )
        )
    }
    return [found[i] for i in row.note_ids if i in found]


def _limits(version: draft_notes.Version) -> dict[str, formats.TextLimit]:
    if not isinstance(version, ChannelAdaptation):
        return {}
    found = formats.limits(version.channel, version.format)
    return {} if found is None else {t.field: t for t in found.texts}


async def editor_input(session: AsyncSession, row: DraftNoteRun) -> NotesRequest:
    """What the note editor reads: the draft's texts with their limits, the claims the
    content may use, and the notes."""
    version = await draft_notes.version_of(session, row.brand_id, row.subject_type, row.version_id)
    brand = await session.get(Brand, row.brand_id)
    if brand is None:
        raise not_found("brand")
    source = version
    if isinstance(version, ChannelAdaptation):
        parent = await session.get(MasterContent, version.master_content_id)
        if parent is None:
            raise not_found("master content")
        source = parent
    assert isinstance(source, MasterContent)  # noqa: S101
    known = await claims.by_id(session, set(source.claim_ids))
    limits = _limits(version)
    fields = []
    for name, text in draft_notes.texts_of(version).items():
        limit = limits.get(name.partition("[")[0])
        fields.append(
            NoteField(
                name=name,
                text=text,
                max_length=limit.max_length if limit else None,
                counting=limit.counting if limit else "characters",
            )
        )
    content = (
        f"{version.channel} {version.format}"
        if isinstance(version, ChannelAdaptation)
        else "master content"
    )
    return NotesRequest(
        brand_name=brand.name[:200],
        language=brand.default_language,
        content=content,
        fields=fields,
        claims=[
            CopyClaim(claim_id=c.id, text=c.claim_text[:2_000])
            for c in known.values()
            if c.brand_id == row.brand_id
        ][:20],
        notes=[
            ReviewerNote(
                ref=f"n{i + 1}",
                field=n.field,
                kind="suggestion" if n.kind == "suggestion" else "comment",
                quote=n.quote,
                replacement=n.replacement,
                comment=n.body,
            )
            for i, n in enumerate(await _notes(session, row))
        ],
    )


async def _close(
    session: AsyncSession, ctx: OrgContext, row: DraftNoteRun, status: str, reason: str | None
) -> DraftNoteRun:
    row.status, row.reason, row.finished_at = status, reason, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"draft_note_run.{status}",
        "draft_note_run",
        row.id,
        {
            "reason": reason,
            "result_version_id": str(row.result_version_id) if row.result_version_id else None,
            "outcome": row.outcome,
        },
    )
    return row


def _refusal(problem: ProblemError) -> str:
    line = f"The new version was refused: {problem.title}"
    if isinstance(problem.detail, list) and problem.detail:
        line += f" ({'; '.join(str(d) for d in problem.detail[:5])})"
    return line[:1000]


async def record_answer(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, execution_id: UUID
) -> DraftNoteRun:
    """Keeps the note editor's answers from its stored run: its changes as one new version
    in the run's name, sent for checks, and its replies on the notes."""
    row = await _locked(session, run_id)
    if row.status != "working":
        return row
    run = await session.get(AgentExecution, execution_id)
    if run is None or run.brand_id != row.brand_id:
        raise not_found("agent execution")
    if run.status != "succeeded" or run.output_contract != ANSWERS_CONTRACT or run.output is None:
        raise ProblemError(422, "no_output", "the run gave no usable answer")
    row.agent_execution_id = run.id
    version = await draft_notes.version_of(
        session, row.brand_id, row.subject_type, row.version_id, lock=True
    )
    if version.status != "draft":
        return await _close(session, ctx, row, "failed", DRAFT_MOVED)
    answers = {a.ref: a for a in NoteAnswers.model_validate(run.output).answers}
    writer = OrgContext(run.organization_id, "agent", run.id, permissions=_WRITE)

    texts = draft_notes.texts_of(version)
    outcome: dict[str, str] = {}
    applied: list[DraftNote] = []
    replies: list[tuple[DraftNote, str]] = []
    for i, note in enumerate(await _notes(session, row)):
        answer = answers.get(f"n{i + 1}")
        if answer is None:
            continue
        if note.status != "open":
            outcome[str(note.id)] = SETTLED
            continue
        if answer.action == "reply":
            replies.append((note, answer.reply or ""))
            outcome[str(note.id)] = "answered"
            continue
        if answer.action == "accept":
            changes = [(note.field, note.quote or "", note.replacement or "")]
        else:
            changes = [(c.field, c.quote, c.replacement) for c in answer.changes]
        attempt = dict(texts)
        for field, quote, replacement in changes:
            current = attempt.get(field)
            if current is None or not quote or current.count(quote) != 1:
                break
            attempt[field] = current.replace(quote, replacement)
        else:
            texts = attempt
            applied.append(note)
            outcome[str(note.id)] = "applied"
            if answer.reply and answer.reply.strip():
                replies.append((note, answer.reply))
            continue
        outcome[str(note.id)] = GONE

    new: draft_notes.Version | None = None
    if applied:
        try:
            async with session.begin_nested():
                new = await draft_notes.write_version(session, writer, row.brand_id, version, texts)
        except ProblemError as problem:
            return await _close(session, ctx, row, "failed", _refusal(problem))
    now = datetime.now(UTC)
    for note, reply in replies:
        # The agent's words on the note: its answer, or what it changed.
        note.reply, note.replied_at = reply.strip()[:2000], now
        note.replied_by_type, note.replied_by_id = "agent", run.id
        if note not in applied:
            note.status = "answered"
    if new is not None:
        draft_notes.mark_applied(applied, new, writer)
        row.result_version_id = new.id
        await session.flush()
        move = adaptations.move if isinstance(new, ChannelAdaptation) else master.move
        await move(session, writer, row.brand_id, new.id, target="in_qa", note=None, now=now)
    row.outcome = outcome
    await session.flush()
    return await _close(session, ctx, row, "done", None)


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, run_id: UUID, reason: str
) -> DraftNoteRun:
    row = await _locked(session, run_id)
    if row.status not in OPEN_NOTE_RUN:
        return row
    return await _close(session, ctx, row, "failed", reason[:1000])
