"use client";

import { Badge, Button, Card, Field, Input, Select, Textarea } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import {
  type DraftNote,
  NOTE_EVENT,
  type NoteRun,
  type NoteQuote,
  type NoteSubject,
  applicable,
  noteFieldLabel,
  noteStatus,
  runMessage,
  segments,
} from "@/lib/draft-notes";
import { addDraftNote, answerDraftNote, askAiForNotes, applyDraftNotes, settleDraftNote } from "@/app/o/[org]/b/[brand]/studio/actions";

import { ActionForm } from "./action-form";

/** Where the notes live: the organization, the brand, and the version shown. */
type Where = readonly [org: string, brand: string, subject: NoteSubject, version: string];

/**
 * A text of a draft that notes can be written on. Selecting words in it starts a suggested
 * change for those words in the notes panel; passages with an open note are marked.
 */
export function NoteTarget({
  field,
  text,
  notes,
  enabled,
}: {
  field: string;
  text: string;
  notes: DraftNote[];
  enabled: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const open = notes.filter((n) => n.field === field && n.status === "open");
  const picked = () => {
    if (!enabled) return;
    const selection = window.getSelection();
    const node = ref.current;
    if (!selection || !node || selection.isCollapsed) return;
    if (!node.contains(selection.anchorNode) || !node.contains(selection.focusNode)) return;
    const quote = selection.toString();
    if (!quote.trim()) return;
    window.dispatchEvent(new CustomEvent<NoteQuote>(NOTE_EVENT, { detail: { field, quote } }));
  };
  return (
    <span ref={ref} className="whitespace-pre-line" data-note-field={field} onMouseUp={picked} onKeyUp={picked} onTouchEnd={picked}>
      {segments(text, open).map((s, i) =>
        s.noteId ? (
          <mark key={i} className="rounded bg-warning/20 px-0.5 text-inherit" title="There is a note on these words">
            {s.text}
          </mark>
        ) : (
          <span key={i}>{s.text}</span>
        ),
      )}
    </span>
  );
}

function NoteRow({
  note,
  where,
  versionOf,
  me,
  canWrite,
  canApprove,
  isDraft,
}: {
  note: DraftNote;
  where: Where;
  versionOf: Record<string, number>;
  me: string;
  canWrite: boolean;
  canApprove: boolean;
  isDraft: boolean;
}) {
  const subject = where[2];
  const apply = (ids: string[]) => applyDraftNotes.bind(null, ...where, ids);
  const answer = (id: string) => answerDraftNote.bind(null, ...where, id);
  const settle = (id: string, to: "dismissed" | "open") => settleDraftNote.bind(null, ...where, id, to);
  const status = noteStatus(note, versionOf);
  const mine = note.author_user_id === me;
  const live = note.status === "open" || note.status === "answered";
  return (
    <li className="flex flex-col gap-2 border-t border-border pt-3 first:border-t-0 first:pt-0" data-testid="draft-note">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-medium">
          {note.kind === "suggestion" ? "Suggested change" : "Comment"} · {noteFieldLabel(subject, note.field)}
        </span>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      {note.kind === "suggestion" ? (
        <p className="text-[13px]">
          <del className="text-fg-muted">{note.quote}</del>{" "}
          {note.replacement ? <ins className="font-medium no-underline">{note.replacement}</ins> : <em>(remove these words)</em>}
        </p>
      ) : note.quote ? (
        <q className="block text-[13px] text-fg-muted">{note.quote}</q>
      ) : null}
      {note.body ? <p className="whitespace-pre-line text-[13px]">{note.body}</p> : null}
      <p className="text-[12px] text-fg-muted">
        {mine ? "You" : "A teammate"} on version {note.made_on_version}
      </p>
      {note.reply ? (
        <p className="whitespace-pre-line border-l-2 border-border pl-3 text-[13px]">
          <span className="font-medium">{note.replied_by_type === "agent" ? "The AI writer" : "The writer"} answered:</span>{" "}
          {note.reply}
        </p>
      ) : null}
      {note.status === "open" && note.kind === "suggestion" && note.fits === false ? (
        <p className="text-[12px] text-fg-muted">These words are no longer in the text, so this cannot be put in as it is.</p>
      ) : null}
      {live ? (
        <div className="flex flex-wrap items-start gap-2">
          {canWrite && isDraft && note.status === "open" && note.kind === "suggestion" && note.fits ? (
            <ActionForm action={apply([note.id])} submitLabel="Make this change" pendingLabel="Changing…" className="flex flex-col gap-2" />
          ) : null}
          {(mine || canApprove) && (
            <ActionForm
              action={settle(note.id, "dismissed")}
              submitLabel="Set aside"
              variant="secondary"
              className="flex flex-col gap-2"
            />
          )}
        </div>
      ) : null}
      {canWrite && live ? (
        <details className="text-[13px]">
          <summary className="cursor-pointer text-accent">{note.reply ? "Change the answer" : "Answer instead"}</summary>
          <ActionForm action={answer(note.id)} submitLabel="Send answer" resetOnSuccess className="mt-2 flex flex-col gap-2">
            <Field id={`reply-${note.id}`} label="Your answer">
              <Textarea id={`reply-${note.id}`} name="reply" rows={2} className="min-h-16" maxLength={2000} required />
            </Field>
          </ActionForm>
        </details>
      ) : null}
      {note.status === "dismissed" && (mine || canApprove) && note.resolved_by_type === "user" ? (
        <ActionForm action={settle(note.id, "open")} submitLabel="Open again" variant="secondary" className="flex flex-col gap-2" />
      ) : null}
    </li>
  );
}

/**
 * The notes on a draft: comments and suggested changes, with a form to add one. Selecting
 * words in the draft fills the form in (see {@link NoteTarget}).
 */
export function DraftNotesPanel({
  where,
  status,
  notes,
  fields,
  versionOf,
  me,
  canWrite,
  canApprove,
  aiCanHandle = false,
  runs = [],
}: {
  where: Where;
  /** The shown version's status. */
  status: string;
  notes: DraftNote[];
  /** Whether the AI writer can be asked to handle the notes. */
  aiCanHandle?: boolean;
  /** The times it was asked, newest first. */
  runs?: NoteRun[];
  fields: { field: string; label: string; text: string }[];
  versionOf: Record<string, number>;
  me: string;
  canWrite: boolean;
  canApprove: boolean;
}) {
  const noting = (status === "draft" || status === "in_qa") && (canWrite || canApprove) && fields.length > 0;
  const [kind, setKind] = useState<"suggestion" | "comment">("suggestion");
  const [field, setField] = useState(fields[0]?.field ?? "");
  const [quote, setQuote] = useState("");
  const [replacement, setReplacement] = useState("");
  const form = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!noting) return;
    const picked = (event: Event) => {
      const { field: where, quote: words } = (event as CustomEvent<NoteQuote>).detail;
      setField(where);
      setQuote(words);
      setReplacement(words);
      form.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
      document.getElementById("note-replacement")?.focus();
    };
    window.addEventListener(NOTE_EVENT, picked);
    return () => window.removeEventListener(NOTE_EVENT, picked);
  }, [noting]);
  const ready = applicable(notes);
  const open = notes.filter((n) => n.status === "open").length;
  const closed = notes.filter((n) => n.status === "applied" || n.status === "dismissed");
  const current = notes.filter((n) => n.status === "open" || n.status === "answered");
  const row = (n: DraftNote) => (
    <NoteRow
      key={n.id}
      note={n}
      where={where}
      versionOf={versionOf}
      me={me}
      canWrite={canWrite}
      canApprove={canApprove}
      isDraft={status === "draft"}
    />
  );
  const ai = runMessage(runs[0], versionOf);
  if (!noting && notes.length === 0) return null;
  return (
    <Card className="flex flex-col gap-4" data-testid="draft-notes">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">Notes on this draft</h2>
        {open ? <Badge tone="warning">{open} open</Badge> : null}
      </div>
      {current.length ? (
        <ul className="flex flex-col gap-3" data-testid="open-notes">{current.map(row)}</ul>
      ) : (
        <p className="text-[13px] text-fg-muted">
          {noting
            ? "No open notes. Select words in the draft to suggest a change to them, or write a comment below."
            : "No open notes."}
        </p>
      )}
      {ai ? (
        <p className="flex items-start gap-2 text-[13px]" data-testid="notes-ai-status" role="status">
          <Badge tone={ai.tone}>AI writer</Badge>
          <span>{ai.text}</span>
        </p>
      ) : null}
      {aiCanHandle && canWrite && status === "draft" && open > 0 && !ai?.working ? (
        <ActionForm
          action={askAiForNotes.bind(null, ...where)}
          submitLabel="Let the AI handle these notes"
          pendingLabel="Asking…"
          variant="secondary"
          className="flex flex-col gap-2"
        >
          <p className="text-[13px] text-fg-muted">
            The AI writer puts in the changes it agrees with and answers the rest. Its changes are saved as a new version and go
            for checks; a person still approves.
          </p>
        </ActionForm>
      ) : null}
      {canWrite && status === "draft" && ready.length > 1 ? (
        <ActionForm
          action={applyDraftNotes.bind(null, ...where, ready.map((n) => n.id))}
          submitLabel={`Make all ${ready.length} changes`}
          pendingLabel="Changing…"
          className="flex flex-col gap-2"
        >
          <p className="text-[13px] text-fg-muted">
            This saves a new version with the suggested words put in. Nothing else in the text changes.
          </p>
        </ActionForm>
      ) : null}
      {canWrite && status === "in_qa" && ready.length ? (
        <p className="text-[13px] text-fg-muted">Take this version back to draft to put the suggested changes in.</p>
      ) : null}
      {noting ? (
        <div ref={form} className="border-t border-border pt-4">
          <ActionForm
            action={addDraftNote.bind(null, ...where)}
            submitLabel={kind === "suggestion" ? "Suggest this change" : "Add comment"}
            onSuccess={() => {
              setQuote("");
              setReplacement("");
            }}
            resetOnSuccess
          >
            <div className="flex gap-2" role="group" aria-label="Kind of note">
              <Button type="button" size="sm" variant={kind === "suggestion" ? "primary" : "secondary"} onClick={() => setKind("suggestion")}>
                Suggest a change
              </Button>
              <Button type="button" size="sm" variant={kind === "comment" ? "primary" : "secondary"} onClick={() => setKind("comment")}>
                Comment
              </Button>
            </div>
            <input type="hidden" name="kind" value={kind} />
            <Field id="note-field" label="Which part">
              <Select id="note-field" name="field" value={field} onChange={(e) => setField(e.target.value)}>
                {fields.map((f) => (
                  <option key={f.field} value={f.field}>
                    {f.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              id="note-quote"
              label={kind === "suggestion" ? "Words to change" : "Words it is about (optional)"}
              hint="Select them in the draft, or paste them here exactly as written."
            >
              <Textarea
                id="note-quote"
                name="quote"
                rows={2}
                className="min-h-16"
                maxLength={2000}
                value={quote}
                onChange={(e) => setQuote(e.target.value)}
                required={kind === "suggestion"}
              />
            </Field>
            {kind === "suggestion" ? (
              <Field id="note-replacement" label="Change them to" hint="Leave empty to remove the words.">
                <Textarea
                  id="note-replacement"
                  name="replacement"
                  rows={2}
                  className="min-h-16"
                  maxLength={20000}
                  value={replacement}
                  onChange={(e) => setReplacement(e.target.value)}
                />
              </Field>
            ) : null}
            <Field id="note-body" label={kind === "suggestion" ? "Why (optional)" : "Your comment"}>
              <Input id="note-body" name="body" maxLength={2000} required={kind === "comment"} />
            </Field>
          </ActionForm>
        </div>
      ) : null}
      {closed.length ? (
        <details className="text-[13px]">
          <summary className="cursor-pointer text-fg-muted">Earlier notes ({closed.length})</summary>
          <ul className="mt-3 flex flex-col gap-3">{closed.map(row)}</ul>
        </details>
      ) : null}
    </Card>
  );
}
