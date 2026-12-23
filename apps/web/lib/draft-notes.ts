import type { components } from "@mos/api-client";

import { fieldLabel } from "./adaptation";

export type DraftNote = components["schemas"]["DraftNoteOut"];
export type NoteRun = components["schemas"]["NoteRunOut"];
export type NoteSubject = "master_content" | "channel_adaptation";

const MASTER_LABEL: Record<string, string> = {
  concept: "The idea",
  headline: "Headline",
  core_message: "Main message",
  body: "Text",
  cta: "What readers should do",
};

/** A field of a version in plain words; a list item (`posts[1]`) is numbered from 1. */
export function noteFieldLabel(subject: NoteSubject, field: string): string {
  if (subject === "master_content") return MASTER_LABEL[field] ?? fieldLabel(field);
  const item = /^([a-z_]+)\[(\d+)\]$/.exec(field);
  return item ? `${fieldLabel(item[1]!)} ${Number(item[2]) + 1}` : fieldLabel(field);
}

/** The version's texts a note can be written on, in the order shown. */
export function noteFields(
  subject: NoteSubject,
  texts: Record<string, string | string[] | null | undefined>,
): { field: string; label: string; text: string }[] {
  const out: { field: string; label: string; text: string }[] = [];
  for (const [name, value] of Object.entries(texts)) {
    if (Array.isArray(value)) {
      value.forEach((text, i) => {
        const field = `${name}[${i}]`;
        out.push({ field, label: noteFieldLabel(subject, field), text });
      });
    } else if (value) {
      out.push({ field: name, label: noteFieldLabel(subject, name), text: value });
    }
  }
  return out;
}

export interface Segment {
  text: string;
  /** The open note whose passage this is. */
  noteId?: string;
}

/**
 * A text cut into plain and marked pieces: the passage of each open note on this field,
 * where it is found. Passages that overlap one already marked are left unmarked.
 */
export function segments(text: string, notes: Pick<DraftNote, "id" | "quote">[]): Segment[] {
  const spans: { start: number; end: number; id: string }[] = [];
  for (const note of notes) {
    if (!note.quote) continue;
    const start = text.indexOf(note.quote);
    if (start < 0) continue;
    const end = start + note.quote.length;
    if (spans.some((s) => start < s.end && s.start < end)) continue;
    spans.push({ start, end, id: note.id });
  }
  spans.sort((a, b) => a.start - b.start);
  const out: Segment[] = [];
  let at = 0;
  for (const span of spans) {
    if (span.start > at) out.push({ text: text.slice(at, span.start) });
    out.push({ text: text.slice(span.start, span.end), noteId: span.id });
    at = span.end;
  }
  if (at < text.length || out.length === 0) out.push({ text: text.slice(at) });
  return out;
}

type Tone = "neutral" | "success" | "warning" | "danger" | "info";

/** Where a note stands, in plain words. */
export function noteStatus(note: DraftNote, versionOf: Record<string, number>): { label: string; tone: Tone } {
  if (note.status === "applied") {
    const version = note.applied_in_id ? versionOf[note.applied_in_id] : undefined;
    return { label: version ? `Changed in version ${version}` : "Changed", tone: "success" };
  }
  if (note.status === "answered") return { label: "Answered", tone: "info" };
  if (note.status === "dismissed") return { label: "Set aside", tone: "neutral" };
  if (note.kind === "suggestion" && note.fits === false) return { label: "Text has changed", tone: "warning" };
  return { label: "Open", tone: "warning" };
}

/** The open suggestions that can go into the listed version, oldest first. */
export const applicable = (notes: DraftNote[]): DraftNote[] =>
  notes.filter((n) => n.kind === "suggestion" && n.status === "open" && n.fits === true);

export const NOTE_EVENT = "mos:note-quote";
export interface NoteQuote {
  field: string;
  quote: string;
  /**
   * Move to the "Change them to" field. Not for a selection made by touch: focusing a field
   * opens the keyboard and clears the selection, so the person could not drag its handles.
   */
  focus: boolean;
}

/** Why a request to the AI writer failed, in plain words (the API keeps the operator's
 * reason, mos.orchestration.draft_notes). */
export function failedWhy(reason: string | null | undefined): string {
  const r = reason ?? "";
  if (r.startsWith("The AI note editor has no active version")) return "it is not switched on for notes yet";
  if (r.startsWith("The draft and its notes do not fit")) return "the text and its notes were too long for it to take in at once";
  if (/time ?out|timed out/i.test(r)) return "it took too long to answer";
  return "it gave no answer it could use";
}

/**
 * What to say about the newest time the AI was asked to handle the notes, or null when
 * there is nothing worth saying (never asked, or its result is an older version).
 */
export function runMessage(
  run: NoteRun | undefined,
  versionOf: Record<string, number>,
): { text: string; tone: Tone; working: boolean } | null {
  if (!run) return null;
  if (run.status === "requested" || run.status === "working")
    return { text: "The AI writer is working through the notes. Refresh the page in a moment.", tone: "info", working: true };
  if (run.status === "failed")
    return {
      text: `The AI writer could not handle the notes this time: ${failedWhy(run.reason)}. Nothing was changed and your notes are still open: ask it again, or make the changes yourself.`,
      tone: "warning",
      working: false,
    };
  const results = Object.values(run.outcome);
  const changed = results.filter((r) => r === "applied").length;
  const answered = results.filter((r) => r === "answered").length;
  const left = results.length - changed - answered;
  const parts = [
    changed ? `made ${changed} ${changed === 1 ? "change" : "changes"}` : "",
    answered ? `answered ${answered} ${answered === 1 ? "note" : "notes"}` : "",
    left ? `left ${left} for you` : "",
  ].filter(Boolean);
  if (!parts.length) return null;
  const version = run.result_version_id ? versionOf[run.result_version_id] : undefined;
  const where = version ? ` Its changes are in version ${version}, which went for checks.` : "";
  return { text: `The AI writer ${parts.join(", ")}.${where}`, tone: "success", working: false };
}
