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
 * The browser's session storage holds one entry per tab, for ten minutes. A form takes an
 * entry back only on the same page and when its own identity (its button and the values the
 * server put in its hidden fields) is the same, so it never lands in another form.
 */

export const RESUME_KEY = "mos.form-resume";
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

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function saveResume(store: Store, entry: ResumeEntry): void {
  try {
    store.setItem(RESUME_KEY, JSON.stringify(entry));
  } catch {
    // Storage full or switched off: the person types again, as before.
  }
}

function read(store: Store): ResumeEntry | null {
  try {
    const raw = store.getItem(RESUME_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<ResumeEntry>;
    if (
      (value.reason !== "step_up" && value.reason !== "update") ||
      typeof value.path !== "string" ||
      typeof value.identity !== "string" ||
      typeof value.at !== "number" ||
      !Array.isArray(value.fields) ||
      !value.fields.every((f) => Array.isArray(f) && f.length === 2 && f.every((x) => typeof x === "string"))
    ) {
      return null;
    }
    const submitter =
      Array.isArray(value.submitter) && value.submitter.length === 2 && value.submitter.every((x) => typeof x === "string")
        ? (value.submitter as [string, string])
        : undefined;
    return {
      reason: value.reason,
      path: value.path,
      identity: value.identity,
      fields: value.fields as [string, string][],
      at: value.at,
      ...(submitter ? { submitter } : {}),
    };
  } catch {
    return null;
  }
}

/**
 * The entry for this form on this page, taken out of storage so it is used once. An old or
 * unreadable entry is dropped; one for another form is left for that form.
 */
export function takeResume(store: Store, path: string, identity: string, now = Date.now()): ResumeEntry | null {
  const entry = read(store);
  if (!entry || now - entry.at > RESUME_MAX_AGE_MS || now < entry.at - 60_000) {
    if (entry || store.getItem(RESUME_KEY) !== null) store.removeItem(RESUME_KEY);
    return null;
  }
  if (entry.path !== path || entry.identity !== identity) return null;
  store.removeItem(RESUME_KEY);
  return entry;
}

/** Next.js's message when the page's save is from another build of the app. */
export function isOldPageError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return error.name === "UnrecognizedActionError" || /Server Action .* was not found on the server/.test(error.message);
}
