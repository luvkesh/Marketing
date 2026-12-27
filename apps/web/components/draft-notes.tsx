"use client";

import { Badge, Button, Card, Field, Input, Segmented, Select, Textarea } from "@mos/ui";
import { ArrowRight, Bot, CornerDownRight, MessageCircle, PencilLine, Plus, Reply, UserRound } from "lucide-react";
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
import { scrollBehavior } from "@/lib/focus";

import { ActionForm } from "./action-form";
import { Art } from "./art";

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
  // When the last touch on the text was: a mouseup that follows a touch is the browser's own,
  // and a selection made by touch is followed through selectionchange (its handles fire no
  // touch events).
  const touched = useRef(0);
  const picked = (focus: boolean) => {
    if (!enabled) return;
    const selection = window.getSelection();
    const node = ref.current;
    if (!selection || !node || selection.isCollapsed) return;
    if (!node.contains(selection.anchorNode) || !node.contains(selection.focusNode)) return;
    const quote = selection.toString();
    if (!quote.trim()) return;
    window.dispatchEvent(new CustomEvent<NoteQuote>(NOTE_EVENT, { detail: { field, quote, focus } }));
  };
  const byTouch = () => Date.now() - touched.current < 60_000;
  const latest = useRef(picked);
  useEffect(() => {
    latest.current = picked;
  });
  useEffect(() => {
    if (!enabled) return;
    let wait: ReturnType<typeof setTimeout> | undefined;
    const changed = () => {
      if (Date.now() - touched.current >= 60_000) return;
      clearTimeout(wait);
      wait = setTimeout(() => latest.current(false), 400);
    };
    document.addEventListener("selectionchange", changed);
    return () => {
      clearTimeout(wait);
      document.removeEventListener("selectionchange", changed);
    };
  }, [enabled]);
  return (
    <span
      ref={ref}
      className="whitespace-pre-line wrap-anywhere"
      data-note-field={field}
      onMouseUp={() => {
        if (!byTouch()) picked(true);
      }}
      onKeyUp={() => picked(true)}
      onTouchStart={() => {
        touched.current = Date.now();
      }}
      onTouchEnd={() => {
        touched.current = Date.now();
        picked(false);
      }}
    >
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
  names,
}: {
  note: DraftNote;
  where: Where;
  versionOf: Record<string, number>;
  me: string;
  names: Readonly<Record<string, string>>;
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
  const suggestion = note.kind === "suggestion";
  const Kind = suggestion ? PencilLine : MessageCircle;
  return (
    <li className="flex gap-3 border-t border-border pt-3 first:border-t-0 first:pt-0" data-testid="draft-note">
      <span
        className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-strong"
        title={suggestion ? "Suggested change" : "Comment"}
      >
        <Kind className="size-4" aria-hidden />
        <span className="sr-only">{suggestion ? "Suggested change" : "Comment"}</span>
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>{noteFieldLabel(subject, note.field)}</Badge>
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="ml-auto inline-flex items-center gap-1 text-[0.75rem] text-fg-muted">
            <UserRound className="size-3.5" aria-hidden />
            {mine ? "You" : (names[note.author_user_id] ?? "A teammate")} · v{note.made_on_version}
          </span>
        </div>
        {suggestion ? (
          <p className="flex flex-wrap items-center gap-1.5 text-[0.8125rem]">
            <del className="rounded-lg bg-surface-muted px-2 py-0.5 text-fg-muted">{note.quote}</del>
            <ArrowRight className="size-4 shrink-0 text-fg-muted" aria-label="becomes" />
            {note.replacement ? (
              <ins className="rounded-lg bg-accent-soft px-2 py-0.5 font-medium no-underline">{note.replacement}</ins>
            ) : (
              <em className="text-fg-muted">removed</em>
            )}
          </p>
        ) : note.quote ? (
          <q className="block text-[0.8125rem] text-fg-muted">{note.quote}</q>
        ) : null}
        {note.body ? <p className="whitespace-pre-line text-[0.8125rem]">{note.body}</p> : null}
        {note.reply ? (
          <p className="flex gap-2 whitespace-pre-line text-[0.8125rem]" data-testid="note-reply">
            <CornerDownRight className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden />
            {note.replied_by_type === "agent" ? (
              <Bot className="mt-0.5 size-4 shrink-0 text-accent-strong" aria-label="The AI writer answered" />
            ) : (
              <UserRound className="mt-0.5 size-4 shrink-0 text-accent-strong" aria-label="The writer answered" />
            )}
            <span>{note.reply}</span>
          </p>
        ) : null}
        {live ? (
          <div className="flex flex-wrap items-start gap-2">
            {canWrite && isDraft && note.status === "open" && suggestion && note.fits ? (
              <ActionForm action={apply([note.id])} submitLabel="Apply" pendingLabel="Changing…" className="flex flex-col gap-2" />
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
          <details className="text-[0.8125rem]">
            <summary className="inline-flex cursor-pointer items-center gap-1 text-accent">
              <Reply className="size-4" aria-hidden />
              {note.reply ? "Change reply" : "Reply"}
            </summary>
            <ActionForm action={answer(note.id)} submitLabel="Send" resetOnSuccess className="mt-2 flex flex-col gap-2">
              <Field id={`reply-${note.id}`} label="Your answer">
                <Textarea id={`reply-${note.id}`} name="reply" rows={2} className="min-h-16" maxLength={2000} required />
              </Field>
            </ActionForm>
          </details>
        ) : null}
        {note.status === "dismissed" && (mine || canApprove) && note.resolved_by_type === "user" ? (
          <ActionForm action={settle(note.id, "open")} submitLabel="Open again" variant="secondary" className="flex flex-col gap-2" />
        ) : null}
      </div>
    </li>
  );
}

/**
 * The notes on a draft: comments and suggested changes, with a form to add one. Selecting
 * words in the draft opens the form and fills it in (see {@link NoteTarget}). Pictures and
 * short labels carry it; the form stays closed until someone wants it.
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
  names = {},
}: {
  where: Where;
  /** Team members' names by user id, so a note says who wrote it (lib/team-names). */
  names?: Readonly<Record<string, string>>;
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
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<"suggestion" | "comment">("suggestion");
  const [field, setField] = useState(fields[0]?.field ?? "");
  const [quote, setQuote] = useState("");
  const [replacement, setReplacement] = useState("");
  const form = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!noting) return;
    const picked = (event: Event) => {
      const { field: where, quote: words, focus } = (event as CustomEvent<NoteQuote>).detail;
      setAdding(true);
      setField(where);
      setQuote(words);
      setReplacement(words);
      // The form may only just have opened: wait for it to be drawn.
      requestAnimationFrame(() => {
        // Not for touch: scrolling away would leave the selection's handles off screen.
        if (!focus) return;
        form.current?.scrollIntoView({ block: "nearest", behavior: scrollBehavior() });
        document.getElementById("note-replacement")?.focus();
      });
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
      names={names}
    />
  );
  const ai = runMessage(runs[0], versionOf);
  const askAi = aiCanHandle && canWrite && status === "draft" && open > 0 && !ai?.working;
  if (!noting && notes.length === 0) return null;
  return (
    <Card className="flex flex-col gap-4" data-testid="draft-notes">
      <div className="flex items-center gap-3">
        <Art name="message-quote" size={40} />
        <h2 className="font-medium">Notes</h2>
        {open ? <Badge tone="warning">{open} open</Badge> : null}
        {noting && !adding ? (
          <Button type="button" size="sm" variant="secondary" className="ml-auto" onClick={() => setAdding(true)}>
            <Plus aria-hidden />
            Add a note
          </Button>
        ) : null}
      </div>
      {current.length ? (
        <ul className="flex flex-col gap-3" data-testid="open-notes">{current.map(row)}</ul>
      ) : (
        <p className="flex items-center gap-3 text-[0.8125rem] text-fg-muted">
          {noting ? <Art name="notebook-pen" size={48} /> : null}
          <span>{noting ? "No open notes. Select words in the draft to suggest a change." : "No open notes."}</span>
        </p>
      )}
      {ai ? (
        <p className="flex items-center gap-2 text-[0.8125rem]" data-testid="notes-ai-status" role="status">
          <Art name="bot" size={28} small />
          <span>{ai.text}</span>
        </p>
      ) : null}
      {askAi || (canWrite && status === "draft" && ready.length > 1) ? (
        <div className="flex flex-wrap items-start gap-2 border-t border-border pt-4">
          {canWrite && status === "draft" && ready.length > 1 ? (
            <ActionForm
              action={applyDraftNotes.bind(null, ...where, ready.map((n) => n.id))}
              submitLabel={`Make all ${ready.length} changes`}
              pendingLabel="Changing…"
              className="flex flex-col gap-2"
            />
          ) : null}
          {askAi ? (
            <span className="inline-flex items-center gap-2" title="The AI writer makes the changes it agrees with and answers the rest. A person still approves.">
              <Art name="sparkles" size={28} small />
              <ActionForm
                action={askAiForNotes.bind(null, ...where)}
                submitLabel="Let the AI handle these notes"
                pendingLabel="Asking…"
                variant="secondary"
                className="flex flex-col gap-2"
              />
            </span>
          ) : null}
        </div>
      ) : null}
      {canWrite && status === "in_qa" && ready.length ? (
        <p className="text-[0.8125rem] text-fg-muted">Take it back to draft to put the changes in.</p>
      ) : null}
      {noting && adding ? (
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
            <Segmented
              name="kind"
              legend="Kind of note"
              hideLegend
              value={kind}
              onValueChange={(value) => setKind(value === "comment" ? "comment" : "suggestion")}
              options={[
                { value: "suggestion", label: "Suggest a change", icon: <PencilLine className="size-4" aria-hidden /> },
                { value: "comment", label: "Comment", icon: <MessageCircle className="size-4" aria-hidden /> },
              ]}
            />
            <Field id="note-field" label="Which part">
              <Select id="note-field" name="field" value={field} onChange={(e) => setField(e.target.value)}>
                {fields.map((f) => (
                  <option key={f.field} value={f.field}>
                    {f.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="note-quote" label={kind === "suggestion" ? "Words to change" : "Words it is about (optional)"}>
              <Textarea
                id="note-quote"
                name="quote"
                rows={2}
                className="min-h-16"
                maxLength={2000}
                placeholder="Select them in the draft"
                value={quote}
                onChange={(e) => setQuote(e.target.value)}
                required={kind === "suggestion"}
              />
            </Field>
            {kind === "suggestion" ? (
              <Field id="note-replacement" label="Change them to">
                <Textarea
                  id="note-replacement"
                  name="replacement"
                  rows={2}
                  className="min-h-16"
                  maxLength={20000}
                  placeholder="Leave empty to remove the words"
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
        <details className="text-[0.8125rem]">
          <summary className="cursor-pointer text-fg-muted">Earlier notes ({closed.length})</summary>
          <ul className="mt-3 flex flex-col gap-3">{closed.map(row)}</ul>
        </details>
      ) : null}
    </Card>
  );
}
