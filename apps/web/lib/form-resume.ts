/**
 * Keeps what a person typed in a form across a page reload, for two cases where the save has
 * to leave the page first:
 *
 * - `step_up`: the change needs a fresh sign-in with the second factor. Save takes the person
 *   to "Confirm it's you" and, back on the page, saves again by itself (owner, 2026-12-22:
 *   "the re-auth process should be on the Save button").
 * - `update`: a new version of the app went live while the page was open, so the page's save
 *   no longer exists on the server (Next.js "Failed to find Server Action"). The page reloads
 *   and puts back what was typed; the person presses Save again.
 *
 * What was typed never goes into the browser's own storage (Semgrep mos-web-no-browser-storage):
 * the web server keeps it for ten minutes in a sealed, httpOnly cookie (app/form-resume/route.ts),
 * next to a flag cookie that says only that something is waiting. A form takes it back only on
 * the same page and when its own identity (its button and the values the server put in its
 * hidden fields) is the same, so it never lands in another form.
 */

/** The sealed cookie that keeps the form, and the flag the page can read. */
export const RESUME_COOKIE = "mos_form_resume";
export const RESUME_FLAG = "mos_form_resume_waiting";
export const RESUME_MAX_AGE_MS = 10 * 60 * 1000;

export type ResumeReason = "step_up" | "update";

export interface ResumeEntry {
  reason: ResumeReason;
  path: string;
  identity: string;
  fields: [string, string][];
  /** The button pressed, when it carried its own name and value (ActionForm `also`). */
  submitter?: [string, string];
  at: number;
}

/** What tells one form from another on a page: its button and its hidden fields. */
export function formIdentity(label: string, hidden: readonly (readonly [string, string])[]): string {
  const sorted = [...hidden].map(([n, v]) => `${n}=${v}`).sort();
  return JSON.stringify([label, sorted]);
}

/** The typed fields worth keeping: text, choices and ticks; never files or hidden fields. */
export function typedFields(
  entries: Iterable<[string, FormDataEntryValue]>,
  hiddenNames: ReadonlySet<string>,
): [string, string][] {
  const out: [string, string][] = [];
  for (const [name, value] of entries) {
    if (typeof value !== "string" || hiddenNames.has(name)) continue;
    out.push([name, value]);
  }
  return out;
}

/** A kept form as the browser sent it, or null when it is not one. */
export function parseEntry(value: unknown): ResumeEntry | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Partial<ResumeEntry>;
  const pair = (x: unknown): x is [string, string] =>
    Array.isArray(x) && x.length === 2 && x.every((y) => typeof y === "string");
  if (
    (v.reason !== "step_up" && v.reason !== "update") ||
    typeof v.path !== "string" ||
    !v.path.startsWith("/") ||
    typeof v.identity !== "string" ||
    typeof v.at !== "number" ||
    !Array.isArray(v.fields) ||
    v.fields.length > 200 ||
    !v.fields.every(pair)
  ) {
    return null;
  }
  return {
    reason: v.reason,
    path: v.path,
    identity: v.identity,
    fields: v.fields,
    at: v.at,
    ...(pair(v.submitter) ? { submitter: v.submitter } : {}),
  };
}

/** Whether a kept form is still fresh and belongs to this form on this page. */
export function belongsHere(entry: ResumeEntry, path: string, identity: string, now = Date.now()): boolean {
  return now - entry.at <= RESUME_MAX_AGE_MS && now >= entry.at - 60_000 && entry.path === path && entry.identity === identity;
}

/** Next.js's message when the page's save is from another build of the app. */
export function isOldPageError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return error.name === "UnrecognizedActionError" || /Server Action .* was not found on the server/.test(error.message);
}
